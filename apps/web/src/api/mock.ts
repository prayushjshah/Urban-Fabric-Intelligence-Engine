import { currentUser } from '@/app/identity';
import type { PingalaApi } from './client';
import {
  MOCK_CODE_PACKS,
  MOCK_ZONE_SUGGESTION,
  mockCodeCheck,
  mockSuggestions,
} from './codeFixtures';
import { fixtures } from './fixtures';
import { mockLibrary } from './mockLibrary';
import {
  isOutsideFixtureArea,
  mockDataStatus,
  NASHIK_AREA_ID,
  type SiteDataRecord,
  type SiteOrigin,
} from './localData';
import { mockBriefGap } from './mockBriefGap';
import { mockPreviews } from './mockPreviews';
import { BASELINE_LABELS, exploreIntent, exploreVariant, modeOf } from './mockBaseline';
import {
  areaM2,
  centroid,
  isLngLatPolygon,
  MAX_SITE_HA,
  MIN_SITE_HA,
  toMetres,
  type LngLat,
} from '@/features/sitePicker/geo';
import { loadMockRecords, saveMockRecords } from './mockPersist';
import { DEFAULT_PROJECT_NAME, nameFromBrief } from './projectName';
import { deriveOption, listing, scaleBuilding } from './mockOptions';
import { STAGE_COUNT, stageLabel } from './stages';
import { variantOptionFacts } from './variantOption';
import { applyValuePatch, VALUE_PATH_LABELS, type ValueOp } from './valuePatch';
import { createValidationBackend, type ValidationUser } from './validation/backend';
import {
  ApiError,
  CANT_DO_MARKER,
  type Brief,
  type Confidentiality,
  type DesignIntent,
  type DesignMode,
  type DesignVariant,
  type EditedIntent,
  type EditOption,
  type ExportBundle,
  type ExportFormat,
  type GeocodeResult,
  type Job,
  type JourneyStepName,
  type Polygon,
  type Problem,
  type Project,
  type ProjectEvent,
  type ProjectState,
  type ReadingFallback,
  type RoadInput,
  type SiteContext,
} from './types';

/**
 * In-browser mock of the public API backed by schema fixtures. Simulates latency and streams
 * generation progress through the eight plain-language stages.
 */

const env = import.meta.env;
const LATENCY_MS = Number(env.VITE_MOCK_LATENCY_MS ?? 350);
const STAGE_MS = Number(env.VITE_MOCK_STAGE_MS ?? 650);
/** Time per design option in an options study (the real engine takes about half a second). */
const OPTION_MS = Math.max(60, Math.round(STAGE_MS * 0.4));
/** Simulated on-demand collection of local data for a new site. */
export const COLLECT_MS = Number(env.VITE_MOCK_COLLECT_MS ?? 3000);
const SEEN_NOTICES_KEY = 'pingala.mock.seenNotices';

/** Mock API calls made in this page (read by tests that must prove nothing was fetched). */
function trackCall(name: string): void {
  const g = globalThis as { __pingalaMockCalls?: string[] };
  (g.__pingalaMockCalls ??= []).push(name);
}

/** Patch edits and generation starts made in this page (read by the Review value-edit tests). */
function trackEdit(entry: { intent_id: string; patch: unknown; child_id: string | null }): void {
  const g = globalThis as { __pingalaMockEdits?: unknown[] };
  (g.__pingalaMockEdits ??= []).push(entry);
}

function trackGeneration(intentId: string): void {
  const g = globalThis as { __pingalaMockGenerations?: string[] };
  (g.__pingalaMockGenerations ??= []).push(intentId);
}

function readSeen(): Set<string> {
  try {
    const raw = globalThis.sessionStorage?.getItem(SEEN_NOTICES_KEY);
    return new Set(raw ? (JSON.parse(raw) as string[]) : []);
  } catch {
    return new Set();
  }
}

function writeSeen(seen: Set<string>): void {
  try {
    globalThis.sessionStorage?.setItem(SEEN_NOTICES_KEY, JSON.stringify([...seen]));
  } catch {
    // storage unavailable: remembered for this page only
  }
}

const CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
export function ulid(): string {
  let out = '';
  for (let i = 0; i < 26; i++) out += CROCKFORD[Math.floor(Math.random() * 32)];
  return out;
}

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const latency = () => wait(LATENCY_MS * (0.7 + Math.random() * 0.6));
const nowIso = () => new Date().toISOString();

type Headline = DesignIntent['headline'];
type DensityValue = 'low' | 'medium' | 'high';
type HeightValue = 'low' | 'mid' | 'high';
type StreetValue = 'intimate' | 'balanced' | 'generous';

const HEIGHT_FACTOR: Record<HeightValue, number> = { low: 0.7, mid: 1, high: 1.4 };
const DENSITY_FACTOR: Record<DensityValue, number> = { low: 0.82, medium: 1, high: 1.18 };
const STREET_FACTOR: Record<StreetValue, number> = { intimate: 1, balanced: 1.15, generous: 1.35 };

/**
 * Broken rules for `?mock=violations` (RFC-0006): two DCPR open-space rules from the same clause
 * (not yet verified by a planner) and one of the designer's own limits, on real building ids.
 */
export function mockViolations(
  variant: DesignVariant,
): DesignVariant['constraint_report']['violations'] {
  const ids = variant.buildings.filter((b) => b.structure !== 'podium').map((b) => b.id);
  const clause = 'Reg. 41(2)(i)(a), Table A, columns 3 and 5 (light & ventilation)';
  return [
    {
      constraint_id: ulid(),
      message: '2 buildings are closer to the side boundary than allowed.',
      actual: 2.4,
      limit: 3.6,
      element_ids: ids.slice(0, 2),
      kind: 'setback_side',
      outcome: 'below_min',
      unit: 'm',
      source: 'code',
      code_ref: { pack: 'dcpr', clause, rule_id: 'dcpr.41.2.table_a.side_open_space' },
      review_status: 'needs_expert_review',
    },
    {
      constraint_id: ulid(),
      message: '1 building is closer to the rear boundary than allowed.',
      actual: 3,
      limit: 4.5,
      element_ids: ids.slice(2, 3),
      kind: 'setback_rear',
      outcome: 'below_min',
      unit: 'm',
      source: 'code',
      code_ref: { pack: 'dcpr', clause, rule_id: 'dcpr.41.2.table_a.rear_open_space' },
      review_status: 'needs_expert_review',
    },
    {
      constraint_id: ulid(),
      message: `Built intensity (FSI ${variant.metrics.fsi_achieved.toFixed(1)}) is above your limit of 2.0.`,
      actual: variant.metrics.fsi_achieved,
      limit: 2,
      element_ids: [],
      kind: 'fsi_max',
      outcome: 'above_max',
      unit: 'ratio',
      source: 'user',
    },
  ];
}

/**
 * Deterministically derive a variant from the fixture geometry and the intent's headline.
 * `?mock=podium` uses the tower-on-podium fixture (RFC-0007); `?mock=violations` makes the
 * design break three rules (RFC-0006). Every design carries massing previews (RFC-0019) unless
 * `?mock=no-previews`.
 */
export function deriveVariant(intent: DesignIntent, seedIndex = 0): DesignVariant {
  const mode = mockMode();
  const bases = mode === 'podium' ? [fixtures.podiumVariant()] : fixtures.variants();
  const base = bases[seedIndex % bases.length] ?? bases[0];
  if (!base) throw new Error('missing variant fixtures');
  const h = intent.headline;
  const hf = HEIGHT_FACTOR[(h.height.value as HeightValue) ?? 'mid'] ?? 1;
  const df = DENSITY_FACTOR[(h.density.value as DensityValue) ?? 'medium'] ?? 1;
  const sf = STREET_FACTOR[(h.street_character.value as StreetValue) ?? 'intimate'] ?? 1;
  const openShare = intent.open_space.ratio.value;
  const openBoost = Math.max(0, openShare - 0.12);

  const variant: DesignVariant = {
    ...base,
    id: ulid(),
    intent_id: intent.id,
    status: 'ready',
    stage: STAGE_COUNT,
    buildings: base.buildings.map((b) => scaleBuilding(b, hf * (0.9 + 0.1 * df))),
    network: {
      edges: base.network.edges.map((e) => ({
        ...e,
        row_width_m: Math.round(e.row_width_m * sf * 10) / 10,
      })),
    },
    metrics: {
      ...base.metrics,
      fsi_achieved: Math.round(base.metrics.fsi_achieved * hf * df * 100) / 100,
      built_area_m2: Math.round(base.metrics.built_area_m2 * hf * df),
      open_space_ratio: Math.round((base.metrics.open_space_ratio + openBoost) * 1000) / 1000,
    },
  };
  // RFC-0018: three massings of the same built-up area; `?mock=no-previews` is an older design
  if (hasMockMode('no-previews')) delete variant.previews;
  else variant.previews = mockPreviews(variant);
  if (hasMockMode('violations')) {
    variant.constraint_report = { passed: false, violations: mockViolations(variant) };
  }
  if (hasMockMode('unchecked')) {
    // RFC-0015: rules a missing site detail kept from running: not broken, never hidden
    variant.constraint_report = {
      passed: true,
      violations: [],
      unchecked: [
        {
          constraint_id: ulid(),
          message:
            "5 DCPR rules could not be checked because the site's 'zone' is not set (Reg. 41(2)(i)(a), Table A). Set it on the site so the design can be checked against them.",
          needs: ['zone'],
          rule_count: 5,
          source: 'code',
          code_ref: {
            pack: 'dcpr',
            clause: 'Reg. 41(2)(i)(a), Table A, columns 3 and 5 (light & ventilation)',
            rule_id: 'dcpr.41.2.table_a.side_open_space',
          },
          review_status: 'needs_expert_review',
        },
      ],
    };
  }
  return variant;
}

interface EditRule {
  test: RegExp;
  apply: (intent: DesignIntent) => void;
  summary: string;
  stages: number[];
}

const setHeadline = <K extends keyof Headline>(intent: DesignIntent, key: K, value: string) => {
  intent.headline[key] = {
    ...intent.headline[key],
    value,
    provenance: { source: 'user' },
  } as Headline[K];
};

/** A request too vague to act on: the mock asks, like the language-model reader. */
const VAGUE_EDIT = /\b(better|nicer|improve|fix it|good)\b/i;
const VAGUE_QUESTION = 'What should feel better: greener, lower buildings or quieter streets?';
const STALE_OPTIONS =
  "Those choices were for an earlier version of the design. Describe the change again and I'll suggest new ones.";
const UNDO_FOLLOW_UP = 'Not what you meant? Tell me more.';
/** Moving one particular place is not possible yet. */
const MOVE_PLACE = /\bmove\b.*\b(park|square|plaza|street|road|building|tower)s?\b/i;
const CANT_MOVE_PLACE =
  "One particular place can't be moved yet; the generator decides where open space goes.";

/**
 * Requests with several valid spatial meanings: the mock offers options like the language-model
 * reader does (the server pre-validates them; here each applies headline values).
 */
interface MockOption extends EditOption {
  headline: Partial<Record<keyof Headline, string>>;
}
const AMBIGUOUS_EDITS: { test: RegExp; question: string; options: MockOption[] }[] = [
  {
    test: /^\s*(make it |a bit |much )?less dense\s*$/i,
    question: 'Less dense in which way?',
    options: [
      {
        id: 'a',
        label: 'Fewer, taller buildings',
        description: 'Same built area on less ground: coverage 45% → 30%, tallest 36 m → 60 m.',
        changes: [
          { path: '/massing/ground_coverage', op: 'set', value: 0.3 },
          { path: '/massing/height_max', op: 'set', value: 60 },
        ],
        headline: { density: 'low', height: 'high' },
      },
      {
        id: 'b',
        label: 'Lower and spread out',
        description: 'Less load per building: tallest 36 m → 18 m, coverage 45% → 55%.',
        changes: [
          { path: '/massing/height_max', op: 'set', value: 18 },
          { path: '/massing/ground_coverage', op: 'set', value: 0.55 },
        ],
        headline: { height: 'low' },
      },
      {
        id: 'c',
        label: 'Simply less built',
        description: 'Same form, less floor area: FSI 2.5 → 2.0.',
        changes: [{ path: '/massing/fsi_target', op: 'set', value: 2 }],
        headline: { density: 'low' },
      },
    ],
  },
  {
    test: /^\s*(make it )?more open\s*$|^\s*open it up\s*$/i,
    question: 'More open in which way?',
    options: [
      {
        id: 'a',
        label: 'More parks and open space',
        description: 'Open space 12% → 25% of the site.',
        changes: [{ path: '/open_space/ratio', op: 'set', value: 0.25 }],
        headline: { density: 'low' },
      },
      {
        id: 'b',
        label: 'Wider streets',
        description: 'Local streets 12 m → 15 m wide.',
        changes: [{ path: '/network/row_width_by_level/local', op: 'set', value: 15 }],
        headline: { street_character: 'generous' },
      },
    ],
  },
];

const EDIT_RULES: EditRule[] = [
  {
    test: /\b(less dense|sparser|lighter|fewer homes)\b/i,
    apply: (i) => setHeadline(i, 'density', 'low'),
    summary: 'Lowered the density.',
    stages: [3, 4, 5, 6, 7, 8],
  },
  {
    test: /\b(denser|more dense|more homes|higher density|more built)\b/i,
    apply: (i) => setHeadline(i, 'density', 'high'),
    summary: 'Raised the density.',
    stages: [3, 4, 5, 6, 7, 8],
  },
  {
    test: /\b(narrow|narrower|tighter|intimate)\b/i,
    apply: (i) => setHeadline(i, 'street_character', 'intimate'),
    summary: 'Made the streets narrower and more intimate.',
    stages: [1, 5, 6],
  },
  {
    test: /\b(wide|wider|broader|generous)\b/i,
    apply: (i) => setHeadline(i, 'street_character', 'generous'),
    summary: 'Made the streets wider.',
    stages: [1, 5, 6],
  },
  {
    test: /\b(lower|shorter|fewer floors|less tall)\b/i,
    apply: (i) => setHeadline(i, 'height', 'low'),
    summary: 'Lowered building heights.',
    stages: [4, 5, 6],
  },
  {
    test: /\b(tall|taller|higher|raise|more floors)\b/i,
    apply: (i) => setHeadline(i, 'height', 'high'),
    summary: 'Raised building heights.',
    stages: [4, 5, 6],
  },
  {
    test: /\b(plaza|square|open space|park|green)\b/i,
    apply: (i) => {
      i.open_space.ratio = {
        ...i.open_space.ratio,
        value: Math.min(0.4, i.open_space.ratio.value + 0.04),
        provenance: { source: 'user' },
      };
    },
    summary: 'Added more open space around the plaza.',
    stages: [2, 7],
  },
];

const problem = (code: Problem['code'], message: string, retryable = false): Problem => ({
  code,
  message,
  retryable,
});

/** Mock place search (the live app asks the gateway's `GET /geocode`). */
const MOCK_PLACES: (GeocodeResult & { keys: string[] })[] = [
  {
    keys: ['andheri', 'mumbai', 'bombay'],
    name: 'Andheri West, Mumbai, Maharashtra, India',
    lon: 72.8347,
    lat: 19.1197,
    bbox: [72.82, 19.105, 72.85, 19.135],
    kind: 'suburb',
  },
  {
    keys: ['kasba peth', 'pune'],
    name: 'Kasba Peth, Pune, Maharashtra, India',
    lon: 73.8554,
    lat: 18.5196,
    bbox: [73.845, 18.51, 73.865, 18.53],
    kind: 'suburb',
  },
  {
    keys: ['ahmedabad', 'navrangpura'],
    name: 'Navrangpura, Ahmedabad, Gujarat, India',
    lon: 72.5596,
    lat: 23.0365,
    bbox: [72.545, 23.025, 72.575, 23.05],
    kind: 'suburb',
  },
  {
    keys: ['london', "king's cross", 'kings cross'],
    name: "King's Cross, London, England, United Kingdom",
    lon: -0.1236,
    lat: 51.5308,
    bbox: [-0.135, 51.525, -0.113, 51.537],
    kind: 'neighbourhood',
  },
];

const ACCEPTED = ['dxf', 'dwg', '3dm', 'kml', 'geojson'] as const;
type AcceptedFormat = (typeof ACCEPTED)[number];
type SiteFormat = NonNullable<SiteContext['source_file']>['format'];

/** Journey records a deep link needs, created in the mock store (mock mode only). */
export interface SeededJourney {
  briefText: string;
  briefId: string;
  site: SiteContext;
  intent: DesignIntent;
  variant: DesignVariant | null;
  /** `?mock=basic-reading` / `?mock=quota-reading`: the brief was read without the model. */
  readingFallback?: ReadingFallback | null;
}

export type MockApi = PingalaApi & {
  /** Create schema-valid records so a step route can be opened directly. */
  seedJourney(projectId: string, opts: { confirmed: boolean; withVariant: boolean }): SeededJourney;
};

export const DEMO_BRIEF =
  'A medieval European town with a modern twist that still supports car traffic — narrow lanes, small squares and a lively main street.';

function mockMode(): string | null {
  try {
    return new URLSearchParams(globalThis.location?.search ?? '').get('mock');
  } catch {
    return null;
  }
}

/** Whether `?mock=` names this mode (several may be combined: `?mock=gap&mock=violations`). */
function hasMockMode(name: string): boolean {
  try {
    return new URLSearchParams(globalThis.location?.search ?? '').getAll('mock').includes(name);
  } catch {
    return false;
  }
}

/**
 * Brief readings without the language model (the designer is told on Review):
 * `?mock=basic-reading` — the model was busy (the first reading of each brief falls back; reading
 * again works); `?mock=quota-reading` — today's limit is reached (every reading falls back).
 */
function mockReadingFallback(firstRead: boolean): ReadingFallback | null {
  const mode = mockMode();
  if (mode === 'quota-reading') return 'quota';
  if (mode === 'basic-reading' && firstRead) return 'unavailable';
  return null;
}

export function createMockApi(): MockApi {
  const projects = new Map<string, Project>();
  const briefs = new Map<string, Brief>();
  const sites = new Map<string, SiteContext>();
  /** Where sites drawn on the map are (lon, lat of the centroid), for coverage suggestions. */
  const siteLocations = new Map<string, LngLat>();
  const intents = new Map<string, DesignIntent>();
  /** Chat-edit turns that offered options (a pick is applied from here, for that version only). */
  const editTurns = new Map<
    string,
    {
      id: string;
      intentId: string;
      options: MockOption[];
      childId: string | null;
      chosen: string | null;
    }
  >();
  const variants = new Map<string, DesignVariant>();
  const exports = new Map<string, ExportBundle>();
  const jobs = new Map<
    string,
    Job & { projectId: string; timers: ReturnType<typeof setTimeout>[] }
  >();
  const listeners = new Map<string, Set<(e: ProjectEvent) => void>>();
  /** Options studies (US4): requested count and the options made so far, per job. */
  const optionJobs = new Map<string, { requested: number; ids: string[] }>();
  /** Briefs read at least once (`?mock=basic-reading`: reading again works). */
  const readBriefs = new Set<string>();
  let seedCounter = 0;
  /** Local data record of each project's latest site (feature 002). */
  const siteData = new Map<string, SiteDataRecord>();
  /** Where the designer left each project (T043), as `PUT /projects/{id}/state` records it. */
  const positions = new Map<string, MockPosition>();
  const seenNotices = readSeen();
  const validation = createValidationBackend();
  const reviewer: ValidationUser = {
    id: currentUser.id,
    name: currentUser.name,
    capabilities: currentUser.mockCapabilities,
  };
  /** Validation calls go through here: tracked, with the usual latency. */
  const validate = async <T>(name: string, run: () => T): Promise<T> => {
    trackCall(name);
    await latency();
    return run();
  };

  const hour = 3600_000;
  for (const p of [
    {
      id: 'demo',
      name: 'Kasba Peth infill, Pune',
      ago: 2 * hour,
      status_label: 'Refining the design',
    },
    {
      id: 'sabarmati',
      name: 'Sabarmati riverside blocks',
      ago: 26 * hour,
      status_label: 'Reviewing the brief',
    },
  ]) {
    projects.set(p.id, {
      id: p.id,
      name: p.name,
      units: 'metric',
      created_at: new Date(Date.now() - p.ago - 48 * hour).toISOString(),
      updated_at: new Date(Date.now() - p.ago).toISOString(),
      status_label: p.status_label,
      confidentiality: 'standard',
      // RFC-0018: projects made before Explore mode existed were migrated to Comply mode
      mode: 'comply',
    });
  }

  const emit = (projectId: string, event: ProjectEvent) => {
    listeners.get(projectId)?.forEach((listener) => listener(event));
  };

  const touch = (projectId: string) => {
    const p = projects.get(projectId);
    if (p) p.updated_at = nowIso();
  };

  /** A brief is never less restricted than its project (RFC-0003). */
  const briefConfidentiality = (projectId: string, asked?: Confidentiality): Confidentiality =>
    projects.get(projectId)?.confidentiality === 'restricted' || asked === 'restricted'
      ? 'restricted'
      : 'standard';

  /** Re-mark a brief; a restricted brief's stored reading keeps no free text. */
  const markBrief = (brief: Brief, level: Confidentiality) => {
    brief.confidentiality = level;
    if (brief.reading) {
      const signals = { ...brief.reading.signals };
      if (level === 'restricted') delete signals.notes;
      brief.reading = { ...brief.reading, signals, confidentiality: level };
    }
  };

  /** RFC-0018: the mode new designs of a project are made in (unknown projects: comply). */
  const projectMode = (projectId: string): DesignMode => modeOf(projects.get(projectId));

  /** An intent takes its project's mode when it is read (each keeps it afterwards). */
  const readInMode = (intent: DesignIntent, site: SiteContext | undefined) => {
    if (projectMode(intent.project_id) === 'explore') exploreIntent(intent, site);
  };

  /** A design takes its intent's mode (never the project's current one, FR-003). */
  const inMode = (variant: DesignVariant, intent: DesignIntent): DesignVariant =>
    modeOf(intent) === 'explore'
      ? exploreVariant(variant, sites.get(intent.site_context_id))
      : variant;

  const requireIntent = (id: string) => {
    const intent = intents.get(id);
    if (!intent)
      throw new ApiError(
        problem('NOT_FOUND', 'We could not find that design reading. Start again from your brief.'),
        404,
      );
    return intent;
  };

  const registerSite = (
    projectId: string,
    format: SiteFormat,
    roads: RoadInput[] = [],
    origin: SiteOrigin = 'fixture',
  ) => {
    const site = fixtures.site.awaitingConfirmation();
    site.id = ulid();
    const mode = mockMode();
    const forced = mode === 'provisional' || mode === 'notice' || mode === 'collecting';
    siteData.set(projectId, {
      siteId: site.id,
      origin: forced ? 'on_demand' : origin,
      collectionStartedAt: forced && mode !== 'collecting' ? Date.now() - COLLECT_MS : Date.now(),
    });
    site.project_id = projectId;
    if (site.source_file) site.source_file.format = format;
    if (format === 'map_pick') site.repairs = [];
    if (roads.length) {
      site.context.adjacent_roads = roads.map((r) => ({
        geometry: {
          type: 'LineString',
          coordinates: [
            [373000, 2046000],
            [373400, 2046000],
          ],
        },
        width_m: r.width_m,
        width_estimated: false,
        class: r.width_m >= 12 ? 'collector' : 'local',
        ...(r.name ? { name: r.name } : {}),
      }));
    }
    sites.set(site.id, site);
    touch(projectId);
    return site;
  };

  const requireSite = (siteId: string) => {
    const site = sites.get(siteId);
    if (!site)
      throw new ApiError(
        problem('NOT_FOUND', 'That site is no longer available. Add the site again.'),
        404,
      );
    return site;
  };

  /** Apply sample code constraints to a site, as the site processor would. */
  const constrain = (
    site: SiteContext,
    codePack: string,
    zone: string | undefined,
    given: Record<string, unknown> = {},
  ) => {
    const template = fixtures.site.constrained();
    // W2a (RFC-0015): without a zone, DCPR gets the one the mapped land use suggests
    const derived = !zone && codePack === 'dcpr' && given.zone === undefined;
    if (derived) zone = MOCK_ZONE_SUGGESTION.value;
    const zoneBasis = zone
      ? derived
        ? {
            source: 'data' as const,
            note: MOCK_ZONE_SUGGESTION.reason,
            shares: { residential: 0.81, commercial: 0.19 },
          }
        : { source: 'user' as const, note: `${zone}: chosen by the designer.` }
      : null;
    const inputs = { ...given, ...(zone ? { zone } : {}) };
    // The sample limits come from a fixture; label code limits with the pack being applied.
    // Generic limits (no statutory rules for the site): no code-sourced constraints at all.
    const templates =
      codePack === 'generic'
        ? template.hard_constraints.filter((c) => c.provenance.source !== 'code')
        : template.hard_constraints;
    site.hard_constraints = templates.map((c) =>
      c.provenance.code_ref
        ? {
            ...c,
            provenance: {
              ...c.provenance,
              code_ref: {
                ...c.provenance.code_ref,
                pack: codePack as NonNullable<typeof c.provenance.code_ref>['pack'],
              },
            },
          }
        : c,
    );
    if (template.buildable_envelope) site.buildable_envelope = template.buildable_envelope;
    site.code_pack = {
      id: codePack as NonNullable<SiteContext['code_pack']>['id'],
      version: codePack === 'dcpr' ? '2034.2026-05' : '1.0.0',
      ...(zone ? { zone } : {}),
      ...(zoneBasis ? { zone_basis: zoneBasis } : {}),
      inputs,
    };
    site.status = 'constrained';
    return inputs;
  };

  const widestRoad = (site: SiteContext) =>
    site.context.adjacent_roads.reduce<number | null>(
      (widest, r) => (widest === null || r.width_m > widest ? r.width_m : widest),
      null,
    );

  /** `GET /projects/{id}/state` (T043), derived from the records like the gateway does. */
  const projectState = (projectId: string): ProjectState => {
    const own = <T extends { project_id?: string | null }>(records: Map<string, T>) =>
      [...records.values()].filter((r) => r.project_id === projectId);
    const position = positions.get(projectId);
    const projectIntents = own(intents);
    const intent =
      (position?.intent_id ? intents.get(position.intent_id) : undefined) ??
      projectIntents.at(-1) ??
      null;
    const site =
      (intent ? sites.get(intent.site_context_id) : undefined) ?? own(sites).at(-1) ?? null;
    let variantId: string | null = null;
    if (position && position.variant_id !== undefined) {
      variantId =
        position.variant_id && variants.has(position.variant_id) ? position.variant_id : null;
    } else if (intent) {
      variantId =
        [...variants.values()].filter((v) => v.intent_id === intent.id).at(-1)?.id ?? null;
    }
    if (!intent) variantId = null;
    const derived: JourneyStepName = variantId
      ? 'refine'
      : !intent
        ? 'describe'
        : intent.status === 'confirmed'
          ? 'generate'
          : 'review';
    let step = position?.step ?? derived;
    if (step === 'generate' && variantId) step = 'refine';
    const project = projects.get(projectId) ?? {
      id: projectId,
      name: DEFAULT_PROJECT_NAME,
      units: 'metric' as const,
      created_at: nowIso(),
      confidentiality: 'standard' as const,
    };
    return structuredClone({
      project,
      step,
      brief: own(briefs).at(-1) ?? null,
      site,
      intent,
      intent_ids: projectIntents.map((i) => i.id).reverse(),
      generation: null,
      current_variant_id: variantId,
      exports: [],
      updated_at: project.updated_at ?? null,
    });
  };

  const api: MockApi = {
    mode: 'mock',

    seedJourney(projectId, { confirmed, withVariant }) {
      if (hasMockMode('explore') && !projects.get(projectId)) {
        // `?mock=explore`: a project in Explore mode whose brief asks for more than the code
        projects.set(projectId, {
          id: projectId,
          name: 'Dense towers, Andheri',
          units: 'metric',
          created_at: nowIso(),
          updated_at: nowIso(),
          status_label: 'Refining the design',
          confidentiality: 'standard',
          mode: 'explore',
        });
      }
      const brief: Brief = {
        id: ulid(),
        project_id: projectId,
        text: DEMO_BRIEF,
        language: 'en',
        reference_sample_ids: [],
        confidentiality: briefConfidentiality(projectId),
      };
      briefs.set(brief.id, brief);
      const site = registerSite(projectId, 'dxf');
      site.confirmed_by_user = true;
      constrain(site, 'dcpr', 'residential', { area_type: 'suburbs' });
      const intent = fixtures.intent.awaitingReview();
      intent.id = ulid();
      intent.project_id = projectId;
      intent.brief_id = brief.id;
      intent.site_context_id = site.id;
      intent.status = confirmed ? 'confirmed' : 'awaiting_review';
      if (hasMockMode('explore')) {
        setHeadline(intent, 'height', 'high');
        setHeadline(intent, 'density', 'high');
      }
      readInMode(intent, site);
      intents.set(intent.id, intent);
      let variant: DesignVariant | null = null;
      if (withVariant) {
        variant = inMode(deriveVariant(intent, seedCounter++), intent);
        variants.set(variant.id, variant);
      }
      const readingFallback = mockReadingFallback(!readBriefs.has(brief.id));
      readBriefs.add(brief.id);
      return { briefText: brief.text, briefId: brief.id, site, intent, variant, readingFallback };
    },

    async listProjects() {
      await latency();
      // Copies, like a server's response: the client's cache must never share the records
      // the mock later changes in place (e.g. a project's mode), or updates go unnoticed.
      return [...projects.values()]
        .sort((a, b) => (b.updated_at ?? b.created_at).localeCompare(a.updated_at ?? a.created_at))
        .map((p) => ({ ...p }));
    },

    async createProject(input) {
      await latency();
      const project: Project = {
        id: ulid().toLowerCase(),
        name: input.name.trim() || 'Untitled project',
        units: input.units ?? 'metric',
        created_at: nowIso(),
        updated_at: nowIso(),
        status_label: 'Describing the brief',
        confidentiality: 'standard',
        // RFC-0018: new projects start in Explore mode (the code is reported, not applied)
        mode: input.mode ?? 'explore',
      };
      projects.set(project.id, project);
      return { ...project };
    },

    async updateProject(projectId, input) {
      await latency();
      const project = projects.get(projectId);
      if (!project) {
        throw new ApiError(
          problem('NOT_FOUND', 'We could not find that project. Open it again from Projects.'),
          404,
        );
      }
      if (input.mode) project.mode = input.mode;
      const level = input.confidentiality;
      if (level) {
        project.confidentiality = level;
        for (const brief of briefs.values()) {
          if (brief.project_id === projectId) markBrief(brief, level);
        }
      }
      return { ...project };
    },

    async submitBrief(projectId, input) {
      await latency();
      if (!input.text.trim()) {
        throw new ApiError(
          problem(
            'VALIDATION_FAILED',
            'The brief is empty. Describe the place you want in a sentence or two.',
          ),
          422,
        );
      }
      const brief: Brief = {
        id: ulid(),
        project_id: projectId,
        text: input.text,
        language: 'en',
        // the generated type spells maxItems 20 as a tuple union; the count is checked upstream
        reference_sample_ids: (input.reference_sample_ids ?? []) as Brief['reference_sample_ids'],
        confidentiality: briefConfidentiality(projectId, input.confidentiality),
        ...(input.user_limits ? { user_limits: input.user_limits } : {}),
      };
      briefs.set(brief.id, brief);
      const project = projects.get(projectId);
      if (project?.name === DEFAULT_PROJECT_NAME && brief.confidentiality === 'standard') {
        // an unnamed project takes its name from the brief, as on the server
        project.name = nameFromBrief(brief.text) ?? project.name;
      }
      touch(projectId);
      return brief;
    },

    async getProjectState(projectId) {
      trackCall('getProjectState');
      await wait(LATENCY_MS / 3);
      return projectState(projectId);
    },

    async saveProjectState(projectId, input) {
      trackCall('saveProjectState');
      await wait(LATENCY_MS / 3);
      const position = { ...positions.get(projectId) };
      if (input.step) position.step = input.step;
      if ('intent_id' in input) position.intent_id = input.intent_id ?? null;
      if ('variant_id' in input) position.variant_id = input.variant_id ?? null;
      positions.set(projectId, position);
      const project = projects.get(projectId);
      if (project && position.step) {
        project.status_label = STATUS_LABELS[position.step];
        project.updated_at = nowIso();
      }
    },

    async uploadSite(projectId, file, options) {
      await latency();
      const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
      if (!ACCEPTED.includes(ext as AcceptedFormat)) {
        throw new ApiError(
          problem(
            'BOUNDARY_UNREADABLE',
            `We can't read .${ext || 'unknown'} files. Upload a DXF, DWG, 3DM, KML or GeoJSON boundary.`,
          ),
          422,
        );
      }
      if (/broken|corrupt/i.test(file.name)) {
        throw new ApiError(fixtures.problems.boundary(), 422);
      }
      return registerSite(
        projectId,
        ext as AcceptedFormat,
        options?.adjacent_roads,
        isOutsideFixtureArea(file.name) ? 'on_demand' : 'fixture',
      );
    },

    async drawSite(projectId, geometry: Polygon, options) {
      await latency();
      if (!isLngLatPolygon(geometry)) {
        // Old projected drawings (metres) are kept as they are.
        const site = registerSite(projectId, 'map_pick', options?.adjacent_roads);
        site.boundary = geometry;
        return site;
      }
      // A site drawn on the real map (WGS84), like the site service: measure it, check the size,
      // and store it in metres (placed at the fixture origin so the mock pipeline still fits).
      const ring = (geometry.coordinates[0] ?? []).slice(0, -1) as LngLat[];
      const areaHa = Math.round((areaM2(ring) / 10_000) * 1000) / 1000;
      if (areaHa < MIN_SITE_HA || areaHa > MAX_SITE_HA) {
        throw new ApiError(
          problem(
            'SITE_OUT_OF_RANGE',
            `This site is ${areaHa.toFixed(2)} ha. Pingala works with sites between ${MIN_SITE_HA} and ${MAX_SITE_HA} ha.`,
          ),
          422,
        );
      }
      const site = registerSite(projectId, 'map_pick', options?.adjacent_roads);
      const metres = toMetres(ring);
      const minX = Math.min(...metres.map((p) => p[0]));
      const minY = Math.min(...metres.map((p) => p[1]));
      const local = metres.map(
        ([x, y]) =>
          [
            Math.round((373_000 + x - minX) * 100) / 100,
            Math.round((2_046_000 + y - minY) * 100) / 100,
          ] as [number, number],
      );
      site.boundary = {
        type: 'Polygon',
        coordinates: [[...local, local[0]] as unknown as Polygon['coordinates'][0]],
      };
      site.area_ha = areaHa;
      siteLocations.set(site.id, centroid(ring));
      return site;
    },

    async confirmSite(siteId) {
      await latency();
      const site = requireSite(siteId);
      site.confirmed_by_user = true;
      if (site.status !== 'constrained') site.status = 'confirmed';
      return site;
    },

    async siteSuggestions(siteId) {
      await latency();
      requireSite(siteId);
      return mockSuggestions(siteId, siteLocations.get(siteId));
    },

    async geocode(query) {
      await latency();
      const q = query.trim().toLowerCase();
      if (q.length < 2) {
        throw new ApiError(
          problem('VALIDATION_FAILED', 'Type a place, area or address to search for.'),
          422,
        );
      }
      return MOCK_PLACES.filter((p) => p.keys.some((k) => k.includes(q) || q.includes(k)))
        .slice(0, 5)
        .map((p) => ({ name: p.name, lon: p.lon, lat: p.lat, bbox: p.bbox, kind: p.kind }));
    },

    async codeCheck(siteId, query = {}) {
      await latency();
      const site = requireSite(siteId);
      const applied = site.code_pack;
      const pack = query.code_pack ?? applied?.id ?? 'dcpr';
      const given: Record<string, unknown> =
        applied && applied.id === pack ? { ...(applied.inputs as Record<string, unknown>) } : {};
      if (query.zone) given.zone = query.zone;
      const isApplied = !!applied && applied.id === pack && !query.zone;
      return mockCodeCheck(siteId, pack, given, isApplied, widestRoad(site));
    },

    async applyConstraints(siteId, input) {
      await latency();
      const site = requireSite(siteId);
      if (site.status !== 'confirmed' && site.status !== 'constrained') {
        throw new ApiError(
          problem(
            'CONFLICT',
            'Confirm the site boundary before applying code rules. Review the boundary and choose Confirm.',
          ),
          409,
        );
      }
      const inputs = constrain(site, input.code_pack, input.zone, input.inputs);
      const check = mockCodeCheck(siteId, input.code_pack, inputs, true, widestRoad(site));
      return {
        site: structuredClone(site),
        missing_inputs: check.missing_inputs.map((m) => m.name),
      };
    },

    async listCodePacks() {
      await latency();
      return structuredClone(MOCK_CODE_PACKS);
    },

    async interpretIntent({ brief_id, site_id }) {
      await wait(LATENCY_MS * 3);
      const brief = briefs.get(brief_id);
      const site = sites.get(site_id);
      if (!brief || !site) {
        throw new ApiError(
          problem('NOT_FOUND', 'We lost track of the brief or site. Add them again and retry.'),
          404,
        );
      }
      const intent = fixtures.intent.awaitingReview();
      intent.id = ulid();
      intent.project_id = brief.project_id;
      intent.brief_id = brief.id;
      intent.site_context_id = site.id;
      if (/\b(dense|tall|high-rise|towers?)\b/i.test(brief.text)) {
        setHeadline(intent, 'height', 'high');
        setHeadline(intent, 'density', 'high');
      }
      readInMode(intent, site);
      intents.set(intent.id, intent);
      const fallback = mockReadingFallback(!readBriefs.has(brief.id));
      readBriefs.add(brief.id);
      return fallback ? { ...intent, reading_fallback: fallback } : intent;
    },

    async editIntent(intentId, edit) {
      await wait(LATENCY_MS * 2);
      const parent = requireIntent(intentId);
      const child: EditedIntent = structuredClone(parent);
      child.id = ulid();
      child.parent_intent_id = parent.id;
      child.status = 'awaiting_review';
      const turnId = ulid();
      if ('choice' in edit) {
        // a picked option: applied from the turn that offered it (no second reading)
        const turn = editTurns.get(edit.choice.turn_id);
        if (
          !turn ||
          turn.intentId !== intentId ||
          (turn.childId && turn.chosen !== edit.choice.option_id)
        ) {
          throw new ApiError(problem('CONFLICT', STALE_OPTIONS), 409);
        }
        if (turn.childId) return structuredClone(requireIntent(turn.childId));
        const option = turn.options.find((o) => o.id === edit.choice.option_id);
        if (!option || option.disabled) throw new ApiError(problem('CONFLICT', STALE_OPTIONS), 409);
        for (const [key, value] of Object.entries(option.headline)) {
          setHeadline(child, key as keyof Headline, value);
        }
        child.change_summary = `${option.label}: ${option.description}`;
        child.affected_stages = [3, 4, 5, 6, 7, 8];
        child.edit_turn = { id: turn.id, interpreted: true };
        turn.childId = child.id;
        turn.chosen = option.id;
        intents.set(child.id, child);
        return child;
      }
      if ('text' in edit) {
        const ambiguous = edit.follow_up
          ? undefined
          : AMBIGUOUS_EDITS.find((a) => a.test.test(edit.text));
        if (ambiguous) {
          const options = structuredClone(ambiguous.options);
          editTurns.set(turnId, { id: turnId, intentId, options, childId: null, chosen: null });
          return {
            question: ambiguous.question,
            options: options.map((o): EditOption => ({
              id: o.id,
              label: o.label,
              description: o.description,
              changes: o.changes,
            })),
            allow_custom: true,
            turn_id: turnId,
          };
        }
        child.edit_turn = { id: turnId, interpreted: true };
        // Like the language-model reader (constitution 2.1.1): ask instead of guessing, say what
        // can't be done yet, and read an answer together with the question it answers.
        const text = edit.follow_up ? `${edit.follow_up.request} ${edit.text}` : edit.text;
        // "move the park …" is about one place, not "more park": leave it out of the rules
        const ruleText = edit.text.replace(MOVE_PLACE, ' ');
        const matched = EDIT_RULES.filter((rule) => rule.test.test(ruleText));
        // Prefer the first match per headline so "less dense" doesn't also trigger "denser".
        const applied = matched.slice(0, 2);
        const unsupported = MOVE_PLACE.test(text) ? CANT_MOVE_PLACE : '';
        if (!applied.length && !edit.follow_up && VAGUE_EDIT.test(text)) {
          return { question: VAGUE_QUESTION, allow_custom: true, turn_id: turnId };
        }
        if (!applied.length && unsupported) return { unsupported };
        applied.forEach((rule) => rule.apply(child));
        child.change_summary = applied.length
          ? applied.map((r) => r.summary).join(' ')
          : "I couldn't tell what to change. Try naming streets, heights, density or open space.";
        if (unsupported) child.change_summary += ` ${CANT_DO_MARKER} ${unsupported}`;
        child.affected_stages = [...new Set(applied.flatMap((r) => r.stages))].sort(
          (a, b) => a - b,
        );
      } else {
        const labels: string[] = [];
        const valueOps: ValueOp[] = [];
        for (const op of edit.patch) {
          const match = /^\/headline\/(density|height|street_character)\/value$/.exec(op.path);
          if (match && op.op === 'replace' && typeof op.value === 'string') {
            const key = match[1] as keyof Headline;
            setHeadline(child, key, op.value);
            labels.push(`${key.replace('_', ' ')} set to ${op.value}`);
          } else if (op.op === 'replace' && VALUE_PATH_LABELS[op.path]) {
            valueOps.push({ op: 'replace', path: op.path, value: op.value });
          }
        }
        // Review's in-place edits (catalogue parameters): the value becomes the user's own
        const changed = applyValuePatch(child, valueOps, {
          source: 'user',
          user_ref: { user_id: currentUser.id },
          note: 'Changed on Review.',
        });
        for (const label of new Set(changed.map((path) => VALUE_PATH_LABELS[path]))) {
          const value = valueOps.find((op) => VALUE_PATH_LABELS[op.path] === label)?.value;
          labels.push(`${label} set to ${String(value).replace(/_/g, ' ')}`);
        }
        trackEdit({ intent_id: intentId, patch: edit.patch, child_id: child.id });
        child.diff = edit.patch.map((p) => ({ ...p, op: 'replace' as const }));
        child.change_summary = labels.length ? `${labels.join('; ')}.` : 'No change.';
        child.change_summary =
          child.change_summary.charAt(0).toUpperCase() + child.change_summary.slice(1);
        child.affected_stages = [1, 2, 3, 4, 5, 6, 7, 8];
      }
      intents.set(child.id, child);
      return child;
    },

    async editFeedback(turnId, input) {
      await latency();
      const undone = input.outcome === 'undone';
      return {
        turn_id: turnId,
        recorded: false,
        intent_id: null,
        follow_up: undone ? UNDO_FOLLOW_UP : null,
      };
    },

    async confirmIntent(intentId) {
      await latency();
      const intent = requireIntent(intentId);
      intent.status = 'confirmed';
      return intent;
    },

    async startGeneration(projectId, input) {
      trackGeneration(input.intent_id);
      await latency();
      const intent = requireIntent(input.intent_id);
      if (intent.status !== 'confirmed') {
        throw new ApiError(
          problem('INTENT_NOT_CONFIRMED', 'Confirm the design reading before generating.'),
          409,
        );
      }
      const stages =
        intent.affected_stages?.length && intent.parent_intent_id
          ? intent.affected_stages
          : Array.from({ length: STAGE_COUNT }, (_, i) => i + 1);
      const job: Job & { projectId: string; timers: ReturnType<typeof setTimeout>[] } = {
        id: ulid(),
        kind:
          intent.parent_intent_id && input.strategy !== 'options' ? 'regeneration' : 'generation',
        status: 'queued',
        projectId,
        timers: [],
      };
      jobs.set(job.id, job);
      const fail = mockMode() === 'fail-generation';
      const publicJob = (): Job => ({
        id: job.id,
        kind: job.kind,
        status: job.status,
        ...(job.progress ? { progress: job.progress } : {}),
        ...(job.result_ids ? { result_ids: [...job.result_ids] } : {}),
      });

      if (input.strategy === 'options') {
        // US4: options stream in one by one, then the set is ranked best first.
        const n = Math.max(1, Math.min(50, input.n_variants ?? 10));
        const baseSeed = input.seed ?? 1000 + seedCounter++ * 97;
        const study = { requested: n, ids: [] as string[] };
        optionJobs.set(job.id, study);
        const site = sites.get(intent.site_context_id);
        const breakRule = mockMode() === 'option-violation';
        job.result_ids = [];
        for (let index = 0; index < n; index++) {
          job.timers.push(
            setTimeout(
              () => {
                if (job.status === 'cancelled') return;
                const option = inMode(
                  deriveOption(
                    deriveVariant(intent, index),
                    intent,
                    site,
                    index,
                    baseSeed,
                    ulid(),
                    breakRule && index === 2,
                  ),
                  intent,
                );
                variants.set(option.id, option);
                study.ids.push(option.id);
                job.status = 'running';
                job.result_ids = [...study.ids];
                job.progress = {
                  stage: index + 1,
                  of: n,
                  label: `Making options: ${index + 1} of ${n} ready`,
                };
                emit(projectId, { type: 'job.progress', job: publicJob() });
                if (index === n - 1) {
                  const ranked = listing(
                    job.id,
                    'succeeded',
                    n,
                    study.ids.map((id) => variants.get(id)).filter((v): v is DesignVariant => !!v),
                  );
                  study.ids = ranked.options.map((o) => o.variant_id);
                  job.result_ids = [...study.ids];
                  job.status = 'succeeded';
                  job.progress = { stage: n, of: n, label: 'Options ready' };
                  touch(projectId);
                  emit(projectId, { type: 'job.succeeded', job: publicJob() });
                }
              },
              OPTION_MS * (index + 1) + 30,
            ),
          );
        }
        return publicJob();
      }

      stages.forEach((stage, index) => {
        job.timers.push(
          setTimeout(
            () => {
              if (job.status === 'cancelled') return;
              if (fail && index === 2) {
                job.status = 'failed';
                emit(projectId, {
                  type: 'job.failed',
                  job: publicJob(),
                  problem: problem(
                    'GENERATION_FAILED',
                    'Generation stopped partway through. Your earlier results are safe — try again.',
                    true,
                  ),
                });
                job.timers.forEach(clearTimeout);
                return;
              }
              job.status = 'running';
              job.progress = { stage, of: STAGE_COUNT, label: stageLabel(stage) };
              emit(projectId, { type: 'job.progress', job: publicJob() });
            },
            STAGE_MS * index + 30,
          ),
        );
      });
      job.timers.push(
        setTimeout(
          () => {
            if (job.status !== 'running') return;
            const variant = inMode(deriveVariant(intent, seedCounter++), intent);
            if (input.seed != null) variant.seed = input.seed;
            variants.set(variant.id, variant);
            job.status = 'succeeded';
            job.result_ids = [variant.id];
            touch(projectId);
            emit(projectId, { type: 'job.succeeded', job: publicJob() });
          },
          STAGE_MS * stages.length + 60,
        ),
      );
      return publicJob();
    },

    async cancelJob(jobId) {
      const job = jobs.get(jobId);
      if (!job) return;
      job.status = 'cancelled';
      job.timers.forEach(clearTimeout);
      emit(job.projectId, {
        type: 'job.cancelled',
        job: { id: job.id, kind: job.kind, status: 'cancelled' },
      });
    },

    async getJob(jobId) {
      await latency();
      const job = jobs.get(jobId);
      if (!job) throw new ApiError(problem('NOT_FOUND', 'That task has finished or expired.'), 404);
      return {
        id: job.id,
        kind: job.kind,
        status: job.status,
        ...(job.progress ? { progress: job.progress } : {}),
        ...(job.result_ids ? { result_ids: job.result_ids } : {}),
      };
    },

    async getVariant(variantId) {
      await latency();
      const variant = variants.get(variantId);
      if (!variant)
        throw new ApiError(
          problem('NOT_FOUND', 'We could not find that design. Generate it again.'),
          404,
        );
      return structuredClone(variant);
    },

    async getOptions(jobId) {
      await wait(LATENCY_MS / 3);
      const study = optionJobs.get(jobId);
      const job = jobs.get(jobId);
      if (!study || !job)
        throw new ApiError(problem('NOT_FOUND', 'Those options are no longer available.'), 404);
      return listing(
        jobId,
        job.status,
        study.requested,
        study.ids.map((id) => variants.get(id)).filter((v): v is DesignVariant => !!v),
      );
    },

    async promoteVariant(variantId, intentId) {
      await latency();
      const variant = variants.get(variantId);
      if (!variant) throw new ApiError(problem('NOT_FOUND', 'We could not find that option.'), 404);
      const base = requireIntent(variant.intent_id);
      const target = intentId ? requireIntent(intentId) : base;
      const option = variantOptionFacts(variant).option;
      const label = option?.label ?? 'the chosen design';
      const desired: DesignIntent = structuredClone(base);
      for (const [pointer, value] of Object.entries(option?.params ?? {})) {
        const [group, name] = pointer.split('/').filter(Boolean);
        const node = (desired as unknown as Record<string, Record<string, unknown>>)[group ?? '']?.[
          name ?? ''
        ] as { value: number; provenance: Record<string, unknown> } | undefined;
        if (!node) continue;
        node.value = value;
        node.provenance = {
          ...node.provenance,
          note: `Set by ${label}, chosen from the design options.`,
        };
      }
      const child: DesignIntent = {
        ...structuredClone(target),
        headline: desired.headline,
        network: desired.network,
        mobility: desired.mobility,
        blocks: desired.blocks,
        massing: desired.massing,
        street_edge: desired.street_edge,
        facade: desired.facade,
        open_space: desired.open_space,
        id: ulid(),
        parent_intent_id: target.id,
        status: 'confirmed',
        change_summary: `Now working on ${label}.`,
      };
      intents.set(child.id, child);
      touch(target.project_id);
      return {
        intent: child,
        variant: { ...structuredClone(variant), status: 'promoted' },
        change_summary: `Now working on ${label}.`,
      };
    },

    async explain(variantId, query) {
      await latency();
      const variant = variants.get(variantId) ?? fixtures.variants()[0];
      if (!variant) throw new ApiError(problem('NOT_FOUND', 'Nothing to explain yet.'), 404);
      const element = query.element;
      const building = variant.buildings.find((b) => b.id === element);
      const edge = variant.network.edges.find((e) => e.id === element);
      const refs = building?.rule_refs ?? edge?.rule_refs ?? [];
      const rule =
        variant.rules.find((r) => refs.includes(r.id)) ??
        variant.rules.find((r) => r.applies_to?.includes(element ?? '')) ??
        variant.rules[0];
      if (!rule)
        throw new ApiError(problem('NOT_FOUND', 'No rule is attached to this element.'), 404);
      return { statement: rule.statement, rationale: rule.rationale, provenance: rule.provenance };
    },

    async briefGap(variantId) {
      await latency();
      const variant = variants.get(variantId);
      const intent = variant ? intents.get(variant.intent_id) : undefined;
      if (!variant || !intent) {
        throw new ApiError(problem('NOT_FOUND', 'We lost track of this design.'), 404);
      }
      return mockBriefGap(intent, variant, hasMockMode('gap'));
    },

    async createExport(projectId, variantId, input) {
      await latency();
      const variant = variants.get(variantId);
      if (variant && !variant.constraint_report.passed && !input.allow_violations) {
        throw new ApiError(
          problem(
            'CONSTRAINT_VIOLATION',
            'This design breaks a local rule, so it cannot be exported as compliant. Export it with a violation label, or fix it in Refine.',
          ),
          409,
        );
      }
      const template = fixtures.exports.rhino();
      const sizes: Record<ExportFormat, number> = {
        '3dm': 1_204_332,
        ifc: 2_406_118,
        dxf: 612_004,
        gltf: 1_880_210,
        obj: 1_530_442,
        geojson: 402_887,
        pdf_book: 3_811_020,
        xlsx: 88_310,
      };
      const names: Record<ExportFormat, string> = {
        '3dm': 'model.3dm',
        ifc: 'model.ifc',
        dxf: 'plan.dxf',
        gltf: 'model.glb',
        obj: 'model_obj.zip',
        geojson: 'layers.geojson',
        pdf_book: 'guidelines.pdf',
        xlsx: 'schedule.xlsx',
      };
      const bundle: ExportBundle = {
        ...template,
        id: ulid(),
        variant_id: variantId,
        formats: input.formats as ExportBundle['formats'],
        files: input.formats.map((format) => ({
          format,
          uri: `mock://exports/${projectId}/${names[format]}`,
          size_bytes: sizes[format],
          checksum: template.files[0]?.checksum ?? 'sha256:mock',
        })),
        ...exportLabels(variant),
        simplifications: input.formats.includes('geojson')
          ? ['Arcades are shown as building footprints in GeoJSON.']
          : [],
        status: 'building',
      };
      const job: Job & { projectId: string; timers: ReturnType<typeof setTimeout>[] } = {
        id: ulid(),
        kind: 'export',
        status: 'running',
        projectId,
        timers: [],
      };
      jobs.set(job.id, job);
      exports.set(bundle.id, bundle);
      job.timers.push(
        setTimeout(() => {
          if (job.status === 'cancelled') return;
          bundle.status = 'ready';
          job.status = 'succeeded';
          job.result_ids = [bundle.id];
          emit(projectId, {
            type: 'job.succeeded',
            job: { id: job.id, kind: 'export', status: 'succeeded', result_ids: [bundle.id] },
          });
        }, LATENCY_MS * 3),
      );
      return { id: job.id, kind: 'export', status: 'running' };
    },

    async downloadExportFile(exportId, format) {
      await latency();
      if (!exports.has(exportId))
        throw new ApiError(
          problem('NOT_FOUND', 'That download has expired. Create it again.'),
          404,
        );
      return new Blob(
        [`Pingala demo export (${format}). Real files come from the export service.\n`],
        { type: 'text/plain' },
      );
    },

    async getExport(exportId) {
      await latency();
      const bundle = exports.get(exportId);
      if (!bundle)
        throw new ApiError(
          problem('NOT_FOUND', 'That download has expired. Create it again.'),
          404,
        );
      return structuredClone(bundle);
    },

    async createShareLink(projectId) {
      await latency();
      const id = ulid();
      const origin = globalThis.location?.origin ?? 'https://app.pingala.example';
      return {
        id,
        url: `${origin}/share/${projectId}-${id.slice(0, 10).toLowerCase()}`,
        permission: 'view',
      };
    },

    async searchPrecedents(query, k = 20, options = {}) {
      await latency();
      return mockLibrary.search(query, k, options);
    },

    async listPrecedents() {
      await latency();
      return { version: 'mock', samples: mockLibrary.places() };
    },

    async getPrecedent(sampleId) {
      await latency();
      const detail = mockLibrary.detail(sampleId);
      if (!detail)
        throw new ApiError(
          problem('NOT_FOUND', "We couldn't find that place in the library. Pick another one."),
          404,
        );
      return detail;
    },

    async getCapabilities() {
      await latency();
      return [...currentUser.mockCapabilities];
    },

    async getDataStatus(projectId) {
      await latency();
      return mockDataStatus({
        projectId,
        record: siteData.get(projectId),
        now: Date.now(),
        collectMs: COLLECT_MS,
        area: () => validation.designerStatus(NASHIK_AREA_ID),
        seen: seenNotices,
        forceNotice: mockMode() === 'notice',
      });
    },

    async markDataNoticeSeen(_projectId, noticeId) {
      seenNotices.add(noticeId);
      writeSeen(seenNotices);
      await latency();
    },

    async refreshLocalData(siteId) {
      await wait(LATENCY_MS * 2);
      requireSite(siteId);
      return {
        site_id: siteId,
        summary:
          mockMode() === 'notice'
            ? 'Rules re-checked on verified local data. The permissible FSI is now 1.5. Nothing regenerates until you choose to.'
            : 'Rules re-checked on verified local data. Nothing regenerates until you choose to.',
        conflicts: [],
      };
    },

    reviewQueue: () => validate('reviewQueue', () => validation.queue(reviewer)),
    reviewArea: (id) => validate('reviewArea', () => validation.area(reviewer, id)),
    claimLayer: (id, layer) => validate('claimLayer', () => validation.claim(reviewer, id, layer)),
    releaseLayer: (id, layer) =>
      validate('releaseLayer', () => validation.release(reviewer, id, layer)),
    layerItems: (id, layer) => validate('layerItems', () => validation.items(reviewer, id, layer)),
    validationAction: (id, input) =>
      validate('validationAction', () => validation.action(reviewer, id, input)),
    completeLayer: (id, layer) =>
      validate('completeLayer', () => validation.complete(reviewer, id, layer)),
    submitReview: (id, input) =>
      validate('submitReview', () => validation.review(reviewer, id, input)),
    areaHistory: (id) => validate('areaHistory', () => validation.history(reviewer, id)),
    getDataSettings: () => validate('getDataSettings', () => validation.settings(reviewer)),
    updateDataSettings: (patch) =>
      validate('updateDataSettings', () => validation.updateSettings(reviewer, patch)),

    subscribe(projectId, listener) {
      let set = listeners.get(projectId);
      if (!set) {
        set = new Set();
        listeners.set(projectId, set);
      }
      set.add(listener);
      return () => {
        set.delete(listener);
      };
    },
  };

  return keepServerRecords(api, {
    projects,
    briefs,
    sites,
    intents,
    variants,
    siteData,
    positions,
  });
}

/**
 * What an export says about the rules (RFC-0018): an Explore design beyond its baseline is never
 * compliant, and says so in every file; Comply designs keep today's labels.
 */
function exportLabels(
  variant: DesignVariant | undefined,
): Pick<ExportBundle, 'compliant' | 'violation_label' | 'mode' | 'baseline_note'> {
  const report = variant?.constraint_report;
  if (!variant || !report) return { compliant: true };
  if (modeOf(variant) !== 'explore') {
    return report.passed
      ? { compliant: true }
      : {
          compliant: false,
          violation_label: `NOT COMPLIANT: breaks ${report.violations.length} rule(s)`,
        };
  }
  const baseline = report.baseline;
  const label = baseline ? (baseline.label ?? BASELINE_LABELS[baseline.pack]) : null;
  const beyond = baseline?.status === 'exceeds' ? baseline.items.length : 0;
  const note = !label
    ? 'Explore mode: no statutory baseline for this site.'
    : beyond
      ? `Explore mode: not held to ${label}; exceeds it on ${beyond} rule${beyond === 1 ? '' : 's'}.`
      : `Explore mode: not held to ${label}; within it on every rule checked.`;
  const compliant = report.passed && beyond === 0;
  const labels: string[] = [];
  if (beyond)
    labels.push(`EXPLORE MODE, NOT COMPLIANT with ${label}: exceeds it on ${beyond} rule(s)`);
  if (!report.passed) labels.push(`breaks ${report.violations.length} limit(s)`);
  return {
    compliant,
    ...(labels.length ? { violation_label: labels.join('; ') } : {}),
    mode: 'explore',
    baseline_note: note,
  };
}

/** Where the designer left a project in the mock server (T043). */
interface MockPosition {
  step?: JourneyStepName;
  intent_id?: string | null;
  variant_id?: string | null;
}

const STATUS_LABELS: Record<JourneyStepName, string> = {
  describe: 'Describing the brief',
  review: 'Reviewing the brief',
  generate: 'Generating the design',
  refine: 'Refining the design',
  export: 'Exporting the design',
};

interface ServerMaps {
  projects: Map<string, Project>;
  briefs: Map<string, Brief>;
  sites: Map<string, SiteContext>;
  intents: Map<string, DesignIntent>;
  variants: Map<string, DesignVariant>;
  siteData: Map<string, SiteDataRecord>;
  positions: Map<string, MockPosition>;
}

type ServerRecords = { [K in keyof ServerMaps]: [string, unknown][] };

/**
 * The mock stands in for the server, so its journey records outlive a reload (mockPersist.ts):
 * saved after every call, loaded before the first one answers.
 */
function keepServerRecords(api: MockApi, maps: ServerMaps): MockApi {
  const ready = loadMockRecords<ServerRecords>().then((saved) => {
    if (!saved) return;
    for (const key of Object.keys(maps) as (keyof ServerMaps)[]) {
      const target = maps[key] as Map<string, unknown>;
      for (const [id, value] of saved[key] ?? []) if (!target.has(id)) target.set(id, value);
    }
  });
  let scheduled = false;
  const save = () => {
    if (scheduled) return;
    scheduled = true;
    setTimeout(() => {
      scheduled = false;
      const records = Object.fromEntries(
        Object.entries(maps).map(([key, map]) => [
          key,
          [...(map as Map<string, unknown>).entries()],
        ]),
      );
      void saveMockRecords(records);
    }, 0);
  };
  const wrapped = { ...api } as Record<string, unknown>;
  for (const [name, value] of Object.entries(api)) {
    if (typeof value !== 'function' || name === 'seedJourney' || name === 'subscribe') continue;
    const call = value as (...args: unknown[]) => Promise<unknown>;
    wrapped[name] = async (...args: unknown[]) => {
      await ready;
      try {
        return await call(...args);
      } finally {
        save();
      }
    };
  }
  const seed = api.seedJourney;
  wrapped.seedJourney = (...args: Parameters<MockApi['seedJourney']>) => {
    const seeded = seed(...args);
    save();
    return seeded;
  };
  return wrapped as unknown as MockApi;
}
