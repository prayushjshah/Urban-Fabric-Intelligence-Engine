import type { DataNotice, DataStatus, LocalDataLayer } from './types';

/**
 * Mock local data status for a project's site (feature 002, US1/US3).
 *
 * - Sites inside the fixture area (the demo projects in Pune) already have verified local data.
 * - A site outside it (an uploaded file named like `nashik-plot.geojson`, or `?mock=provisional`)
 *   simulates on-demand collection for about 3 seconds, then provisional data.
 * - Once validators verify (or flag) the Nashik area in the mock validation window, the designer
 *   gets a one-time notice. `?mock=notice` shows a verified-with-changes notice directly.
 */

export type SiteOrigin = 'fixture' | 'on_demand';

export interface SiteDataRecord {
  siteId: string;
  origin: SiteOrigin;
  /** When on-demand collection started (ms). */
  collectionStartedAt: number;
}

export const NASHIK_AREA_ID = 'nashik-gangapur';

const LAYER_NAMES: [string, string][] = [
  ['streets', 'Streets'],
  ['buildings', 'Buildings'],
  ['land_use', 'Land use'],
];

const STAGE_LABELS = ['Getting streets…', 'Getting buildings…', 'Getting land use…'];

/** An uploaded boundary outside the fixture area (mock heuristic: the file name says so). */
export const isOutsideFixtureArea = (fileName: string) =>
  /nashik|outside|new[-_ ]?city/i.test(fileName);

export interface DesignerAreaStatus {
  status: 'provisional' | 'verified' | 'returned_to_review';
  corrections: { label: string; before: string; after: string }[];
}

export function mockDataStatus(input: {
  projectId: string;
  record: SiteDataRecord | undefined;
  now: number;
  collectMs: number;
  area: () => DesignerAreaStatus;
  seen: ReadonlySet<string>;
  forceNotice: boolean;
}): DataStatus {
  const { projectId, record, now, collectMs } = input;
  const base = { project_id: projectId, notices: [] as DataNotice[], collection: null };
  if (!record) return { ...base, status: 'none', layers: [] };

  if (record.origin === 'fixture' && !input.forceNotice) {
    return {
      ...base,
      status: 'verified',
      layers: LAYER_NAMES.map(([layer, label]) => ({ layer, label, status: 'verified' })),
    };
  }

  const elapsed = now - record.collectionStartedAt;
  if (record.origin === 'on_demand' && elapsed < collectMs) {
    const progress = Math.max(0.04, Math.min(0.99, elapsed / collectMs));
    const stage = Math.min(STAGE_LABELS.length - 1, Math.floor(progress * STAGE_LABELS.length));
    const layers: LocalDataLayer[] = LAYER_NAMES.map(([layer, label], index) => ({
      layer,
      label,
      status: index < stage ? 'provisional' : 'collecting',
    }));
    return {
      ...base,
      status: 'collecting',
      layers,
      collection: {
        id: `col-${record.siteId}`,
        progress,
        label: STAGE_LABELS[stage] ?? 'Getting local data…',
      },
    };
  }

  const heights: LocalDataLayer = {
    layer: 'heights',
    label: 'Building heights',
    status: 'missing',
  };
  const created = new Date(record.collectionStartedAt + collectMs).toISOString();

  if (input.forceNotice) {
    const notice: DataNotice = {
      id: `notice-${projectId}-verified`,
      kind: 'verified_with_changes',
      summary: 'Local data for your site has been checked by a professional, with one change.',
      changes: [
        {
          what: 'Road width along the site',
          old: '9 m',
          new: '12 m',
          affects: 'Permissible FSI rises from 1.1 to 1.5',
        },
      ],
      created_at: created,
      site_id: record.siteId,
    };
    return {
      ...base,
      status: 'verified',
      layers: LAYER_NAMES.map(([layer, label]) => ({ layer, label, status: 'verified' })),
      notices: input.seen.has(notice.id) ? [] : [notice],
    };
  }

  const area = input.area();
  if (area.status === 'verified') {
    const withChanges = area.corrections.length > 0;
    const notice: DataNotice = {
      id: `notice-${projectId}-verified`,
      kind: withChanges ? 'verified_with_changes' : 'verified',
      summary: withChanges
        ? 'Local data for your site has been checked by a professional, with changes.'
        : 'Local data for your site has been checked by a professional. Nothing changed.',
      changes: area.corrections
        .slice(0, 5)
        .map((c) => ({ what: c.label, old: c.before, new: c.after })),
      created_at: new Date(now).toISOString(),
      site_id: record.siteId,
    };
    return {
      ...base,
      status: 'verified',
      layers: LAYER_NAMES.map(([layer, label]) => ({ layer, label, status: 'verified' })),
      notices: input.seen.has(notice.id) ? [] : [notice],
    };
  }
  const layers: LocalDataLayer[] = [
    ...LAYER_NAMES.map(([layer, label]) => ({ layer, label, status: 'provisional' as const })),
    heights,
  ];
  if (area.status === 'returned_to_review') {
    const notice: DataNotice = {
      id: `notice-${projectId}-returned`,
      kind: 'returned_to_review',
      summary:
        'A professional found a problem in the local data for your site. It stays provisional while it is fixed.',
      changes: [],
      created_at: new Date(now).toISOString(),
      site_id: record.siteId,
    };
    return {
      ...base,
      status: 'returned_to_review',
      layers,
      notices: input.seen.has(notice.id) ? [] : [notice],
    };
  }
  return { ...base, status: 'provisional', layers };
}
