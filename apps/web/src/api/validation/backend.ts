import {
  ApiError,
  type AreaLayerState,
  type AreaReview,
  type AreaReviewStatus,
  type AuditEntry,
  type Capability,
  type DataSettings,
  type Problem,
  type ReviewAreaDetail,
  type ReviewerRole,
  type ReviewItem,
  type ReviewItemsPage,
  type ReviewLayer,
  type ReviewLease,
  type ReviewOutcome,
  type ReviewPerson,
  type ReviewQueue,
  type ReviewQueueArea,
  type ReviewSubmit,
  type ValidationActionInput,
} from '../types';
import {
  AREA_FIXTURES,
  areaBbox,
  areaBoundary,
  flaggedFirst,
  generateItems,
  type AreaFixture,
} from './fixtures';
import { LAYER_LABELS, LAYERS } from './layers';
import { needsDecision } from '@/api/validation/flags';

/**
 * In-browser stand-in for the Data Hub review routes (contracts/datahub-api.md, "Validation"),
 * used by the mock API. It applies the same rules the Data Hub must:
 *
 * - only validators see anything; others get a 404-style Problem;
 * - one lease holder per layer (15 minutes); actions need the lease;
 * - a first review needs every layer marked reviewed before "Approve area";
 * - approvals count once per distinct reviewer; merge when approvals ≥ required reviews (2–5);
 * - at most 5 reviewers per area version; a sixth sees that the panel is full;
 * - any flag returns the area to review (a new round; decisions on items are kept);
 * - every action is audited with before/after values.
 *
 * State persists in sessionStorage so a scripted test can switch persona between page loads.
 */

export const MAX_REVIEWERS = 5;
export const LEASE_MS = 15 * 60_000;
const STORAGE_KEY = 'pingala.mock.validation.v1';

export interface ValidationUser extends ReviewPerson {
  capabilities: readonly Capability[];
}

interface Resolution {
  action: 'accept' | 'correct' | 'reject';
  by: ReviewPerson;
  at: string;
  value?: number | string;
  reason?: string;
}

interface AreaState {
  area_version_id: string;
  area_id: string;
  fixture: string;
  number: number;
  status: AreaReviewStatus;
  projects_waiting: number;
  created_at: string;
  reviews: AreaReview[];
  /** reviewer id → layer → progress */
  progress: Record<string, Partial<Record<ReviewLayer, 'in_progress' | 'reviewed'>>>;
  leases: Partial<Record<ReviewLayer, { holder: ReviewPerson; expires_at: string }>>;
  resolutions: Record<string, Resolution>;
  history: AuditEntry[];
}

interface Store {
  settings: DataSettings;
  areas: AreaState[];
  seq: number;
}

const problem = (code: Problem['code'], message: string): Problem => ({
  code,
  message,
  retryable: false,
});

const hidden = () =>
  new ApiError(
    problem(
      'NOT_FOUND',
      "We couldn't find what you were looking for. Check the link and try again.",
    ),
    404,
  );

const conflict = (message: string) => new ApiError(problem('CONFLICT', message), 409);

const ANIL: ReviewPerson = { id: 'usr-anil', name: 'Anil Joshi' };
const PANEL: ReviewPerson[] = [
  { id: 'usr-farah', name: 'Farah Shaikh' },
  { id: 'usr-vikram', name: 'Vikram Patil' },
  { id: 'usr-leela', name: 'Leela Menon' },
  { id: 'usr-sunil', name: 'Sunil Rane' },
  ANIL,
];

function seed(now: number): Store {
  const iso = (msAgo: number) => new Date(now - msAgo).toISOString();
  const hour = 3_600_000;
  const allReviewed = Object.fromEntries(LAYERS.map((l) => [l, 'reviewed' as const]));

  const kasbaItems = generateItems(AREA_FIXTURES.kasba as AreaFixture);
  const kasbaResolutions: Record<string, Resolution> = {};
  for (const item of kasbaItems.filter((i) => i.flags.length)) {
    kasbaResolutions[item.id] = { action: 'accept', by: ANIL, at: iso(20 * hour) };
  }

  return {
    seq: 1,
    settings: { required_reviews: 2, context_band_m: 300 },
    areas: [
      {
        area_version_id: 'nashik-gangapur-v1',
        area_id: 'nashik-gangapur',
        fixture: 'nashik',
        number: 1,
        status: 'awaiting_first_review',
        projects_waiting: 2,
        created_at: iso(2 * hour),
        reviews: [],
        progress: {},
        leases: {},
        resolutions: {},
        history: [
          {
            id: 'h-nashik-1',
            at: iso(2 * hour),
            actor: 'Data Hub',
            action: 'Collected streets, buildings and land use for a new site',
            entity: 'Area',
          },
        ],
      },
      {
        area_version_id: 'pune-kasba-12-v1',
        area_id: 'pune-kasba-12',
        fixture: 'kasba',
        number: 1,
        status: 'awaiting_reviews',
        projects_waiting: 1,
        created_at: iso(26 * hour),
        reviews: [
          {
            reviewer: ANIL,
            ordinal: 1,
            outcome: 'approved',
            started_at: iso(21 * hour),
            completed_at: iso(20 * hour),
          },
        ],
        progress: { [ANIL.id]: allReviewed },
        leases: {},
        resolutions: kasbaResolutions,
        history: [
          {
            id: 'h-kasba-2',
            at: iso(20 * hour),
            actor: ANIL.name,
            action: 'Approved the area (first review)',
            entity: 'Area',
          },
          {
            id: 'h-kasba-1',
            at: iso(26 * hour),
            actor: 'Data Hub',
            action: 'Collected from the background queue',
            entity: 'Area',
          },
        ],
      },
      {
        area_version_id: 'mumbai-dadar-4-v3',
        area_id: 'mumbai-dadar-4',
        fixture: 'dadar',
        number: 3,
        status: 'awaiting_reviews',
        projects_waiting: 0,
        created_at: iso(70 * hour),
        reviews: PANEL.map((reviewer, index) => ({
          reviewer,
          ordinal: index + 1,
          outcome: index === 0 ? ('approved' as const) : null,
          started_at: iso((60 - index) * hour),
          completed_at: index === 0 ? iso(58 * hour) : null,
        })),
        progress: { [(PANEL[0] as ReviewPerson).id]: allReviewed },
        leases: {},
        resolutions: {},
        history: [
          {
            id: 'h-dadar-1',
            at: iso(58 * hour),
            actor: (PANEL[0] as ReviewPerson).name,
            action: 'Approved the area (first review)',
            entity: 'Area',
          },
        ],
      },
      {
        area_version_id: 'ahmedabad-khadia-v1',
        area_id: 'ahmedabad-khadia',
        fixture: 'khadia',
        number: 1,
        status: 'awaiting_first_review',
        projects_waiting: 0,
        created_at: iso(120 * hour),
        reviews: [],
        progress: {},
        leases: {
          buildings: { holder: ANIL, expires_at: new Date(now + 10 * 60_000).toISOString() },
        },
        resolutions: {},
        history: [],
      },
    ],
  };
}

export interface ValidationBackendOptions {
  storage?: Pick<Storage, 'getItem' | 'setItem'> | null;
  now?: () => number;
}

export type ValidationBackend = ReturnType<typeof createValidationBackend>;

export function createValidationBackend(options: ValidationBackendOptions = {}) {
  const now = options.now ?? (() => Date.now());
  const storage = options.storage === undefined ? safeSessionStorage() : options.storage;
  const itemsCache = new Map<string, ReviewItem[]>();

  const load = (): Store => {
    try {
      const raw = storage?.getItem(STORAGE_KEY);
      if (raw) return JSON.parse(raw) as Store;
    } catch {
      // corrupt or unavailable: start again
    }
    const fresh = seed(now());
    save(fresh);
    return fresh;
  };
  function save(store: Store) {
    try {
      storage?.setItem(STORAGE_KEY, JSON.stringify(store));
    } catch {
      // storage unavailable: state lives for this call only
    }
  }

  /** Read, mutate and persist in one step. */
  const withStore = <T>(fn: (store: Store) => T): T => {
    const store = load();
    const result = fn(store);
    save(store);
    return result;
  };

  const iso = () => new Date(now()).toISOString();

  const requireValidator = (user: ValidationUser) => {
    if (!user.capabilities.includes('validator')) throw hidden();
  };

  const findArea = (store: Store, id: string): AreaState => {
    const area = store.areas.find((a) => a.area_version_id === id);
    if (!area) throw hidden();
    return area;
  };

  const baseItems = (area: AreaState): ReviewItem[] => {
    let items = itemsCache.get(area.fixture);
    if (!items) {
      const fixture = AREA_FIXTURES[area.fixture];
      if (!fixture) throw hidden();
      items = generateItems(fixture);
      itemsCache.set(area.fixture, items);
    }
    return items;
  };

  const itemsWithResolutions = (area: AreaState): ReviewItem[] =>
    baseItems(area).map((item) => {
      const resolution = area.resolutions[item.id];
      if (!resolution) return structuredClone(item);
      const copy = structuredClone(item);
      copy.resolution = resolution;
      if (resolution.action === 'correct' && resolution.value !== undefined) {
        copy.value.value = resolution.value;
        copy.value.estimated = false;
      }
      return copy;
    });

  const approvals = (area: AreaState) =>
    new Set(area.reviews.filter((r) => r.outcome === 'approved').map((r) => r.reviewer.id)).size;

  const roleOf = (area: AreaState, user: ReviewPerson): ReviewerRole => {
    if (area.status === 'merged') return 'merged';
    const mine = area.reviews.find((r) => r.reviewer.id === user.id);
    if (mine?.completed_at) return 'already_reviewed';
    if (!mine && area.reviews.length >= MAX_REVIEWERS) return 'panel_full';
    const othersApproved = area.reviews.some(
      (r) => r.reviewer.id !== user.id && r.outcome === 'approved',
    );
    return othersApproved ? 'later_review' : 'first_review';
  };

  const activeLease = (area: AreaState, layer: ReviewLayer) => {
    const lease = area.leases[layer];
    if (!lease) return null;
    if (new Date(lease.expires_at).getTime() <= now()) {
      area.leases[layer] = undefined;
      return null;
    }
    return lease;
  };

  const audit = (area: AreaState, store: Store, entry: Omit<AuditEntry, 'id' | 'at'>) => {
    store.seq += 1;
    area.history.unshift({ id: `h-${store.seq}`, at: iso(), ...entry });
  };

  const summary = (area: AreaState, store: Store, user: ReviewPerson): ReviewQueueArea => {
    const items = itemsWithResolutions(area);
    const flags = Object.fromEntries(
      LAYERS.map((layer) => [
        layer,
        items.filter((i) => i.layer === layer && needsDecision(i) && !i.resolution).length,
      ]),
    ) as Record<ReviewLayer, number>;
    return {
      area_version_id: area.area_version_id,
      area_id: area.area_id,
      name: AREA_FIXTURES[area.fixture]?.name ?? area.area_id,
      status: area.status,
      flags_by_layer: flags,
      flags_total: Object.values(flags).reduce((a, b) => a + b, 0),
      projects_waiting: area.projects_waiting,
      reviews_done: approvals(area),
      reviews_required: store.settings.required_reviews,
      reviewers: area.reviews.length,
      max_reviewers: MAX_REVIEWERS,
      mine: area.reviews.some((r) => r.reviewer.id === user.id),
      can_review: ['first_review', 'later_review'].includes(roleOf(area, user)),
      created_at: area.created_at,
    };
  };

  const detail = (area: AreaState, store: Store, user: ReviewPerson): ReviewAreaDetail => {
    const fixture = AREA_FIXTURES[area.fixture];
    if (!fixture) throw hidden();
    const items = itemsWithResolutions(area);
    const layers: AreaLayerState[] = LAYERS.map((layer) => {
      const lease = activeLease(area, layer);
      const inLayer = items.filter((i) => i.layer === layer);
      return {
        layer,
        label: LAYER_LABELS[layer],
        review_state: area.progress[user.id]?.[layer] ?? 'not_started',
        lease_holder: lease?.holder ?? null,
        lease_expires_at: lease?.expires_at ?? null,
        flags: inLayer.filter((i) => needsDecision(i) && !i.resolution).length,
        items: inLayer.length,
      };
    });
    return {
      area_version_id: area.area_version_id,
      area_id: area.area_id,
      number: area.number,
      name: fixture.name,
      status: area.status,
      required_reviews: store.settings.required_reviews,
      max_reviewers: MAX_REVIEWERS,
      reviews: structuredClone(area.reviews),
      layers,
      my_role: roleOf(area, user),
      bbox: areaBbox(fixture.center),
      boundary: areaBoundary(fixture.center),
      projects_waiting: area.projects_waiting,
    };
  };

  const requireLease = (area: AreaState, layer: ReviewLayer, user: ReviewPerson) => {
    const lease = activeLease(area, layer);
    if (!lease || lease.holder.id !== user.id) {
      throw conflict(
        lease
          ? `${lease.holder.name} is reviewing ${LAYER_LABELS[layer]} right now. You can look, but not change it yet.`
          : `Open ${LAYER_LABELS[layer]} before changing it.`,
      );
    }
  };

  const requireOpenForMe = (area: AreaState, user: ReviewPerson) => {
    const role = roleOf(area, user);
    if (role === 'merged') throw conflict('This area is already verified. Nothing more to review.');
    if (role === 'already_reviewed')
      throw conflict(
        "You've already reviewed this area. The next review must come from a different validator.",
      );
    if (role === 'panel_full')
      throw conflict(
        `The review panel for this area is full: ${MAX_REVIEWERS} validators are already reviewing it.`,
      );
    return role;
  };

  const maybeMerge = (area: AreaState, store: Store) => {
    if (area.status !== 'merged' && approvals(area) >= store.settings.required_reviews) {
      area.status = 'merged';
      area.leases = {};
      audit(area, store, {
        actor: 'Data Hub',
        action: `Merged into the main library as version ${area.number}`,
        entity: 'Area',
      });
      return true;
    }
    return false;
  };

  const formatValue = (value: number | string | undefined, unit: string | null) =>
    value === undefined
      ? ''
      : unit
        ? `${value} ${unit === 'floors' ? 'floors' : unit}`
        : String(value);

  return {
    queue(user: ValidationUser): ReviewQueue {
      requireValidator(user);
      return withStore((store) => ({
        areas: store.areas
          .filter((a) => a.status !== 'merged')
          .map((a) => summary(a, store, user))
          .sort(
            (a, b) =>
              b.projects_waiting - a.projects_waiting || a.created_at.localeCompare(b.created_at),
          ),
      }));
    },

    area(user: ValidationUser, id: string): ReviewAreaDetail {
      requireValidator(user);
      return withStore((store) => detail(findArea(store, id), store, user));
    },

    claim(user: ValidationUser, id: string, layer: ReviewLayer): ReviewLease {
      requireValidator(user);
      return withStore((store) => {
        const area = findArea(store, id);
        requireOpenForMe(area, user);
        const lease = activeLease(area, layer);
        if (lease && lease.holder.id !== user.id) {
          const until = new Date(lease.expires_at).toLocaleTimeString('en-GB', {
            hour: '2-digit',
            minute: '2-digit',
          });
          throw conflict(
            `${lease.holder.name} is reviewing ${LAYER_LABELS[layer]} until ${until}. You can look, but not change it yet.`,
          );
        }
        if (!area.reviews.some((r) => r.reviewer.id === user.id)) {
          area.reviews.push({
            reviewer: { id: user.id, name: user.name },
            ordinal: area.reviews.length + 1,
            outcome: null,
            started_at: iso(),
            completed_at: null,
          });
          audit(area, store, { actor: user.name, action: 'Started a review', entity: 'Area' });
        }
        const next = {
          holder: { id: user.id, name: user.name },
          expires_at: new Date(now() + LEASE_MS).toISOString(),
        };
        area.leases[layer] = next;
        const mine = (area.progress[user.id] ??= {});
        if (!mine[layer]) mine[layer] = 'in_progress';
        return { layer, ...next };
      });
    },

    release(user: ValidationUser, id: string, layer: ReviewLayer): void {
      requireValidator(user);
      withStore((store) => {
        const area = findArea(store, id);
        if (area.leases[layer]?.holder.id === user.id) area.leases[layer] = undefined;
      });
    },

    items(user: ValidationUser, id: string, layer: ReviewLayer): ReviewItemsPage {
      requireValidator(user);
      return withStore((store) => {
        const area = findArea(store, id);
        return {
          items: flaggedFirst(itemsWithResolutions(area).filter((i) => i.layer === layer)),
          next_cursor: null,
        };
      });
    },

    action(user: ValidationUser, id: string, input: ValidationActionInput): void {
      requireValidator(user);
      withStore((store) => {
        const area = findArea(store, id);
        requireOpenForMe(area, user);
        requireLease(area, input.layer, user);
        const items = itemsWithResolutions(area);
        const targets = input.item_ids.map((itemId) => {
          const item = items.find((i) => i.id === itemId && i.layer === input.layer);
          if (!item)
            throw new ApiError(problem('NOT_FOUND', 'That item is no longer in this layer.'), 404);
          return item;
        });
        if (targets.length === 0) return;
        for (const item of targets) {
          let value: number | string | undefined;
          if (input.action === 'correct') {
            const raw = input.after?.[item.value.key];
            value = validateCorrection(item, raw);
          }
          const before = formatValue(item.value.value, item.value.unit);
          area.resolutions[item.id] = {
            action: input.action,
            by: { id: user.id, name: user.name },
            at: iso(),
            ...(value !== undefined ? { value } : {}),
            ...(input.reason ? { reason: input.reason } : {}),
          };
          const verb = { accept: 'Accepted', correct: 'Corrected', reject: 'Rejected' }[
            input.action
          ];
          audit(area, store, {
            actor: user.name,
            action: `${verb} ${item.value.label.toLowerCase()}`,
            entity: `${LAYER_LABELS[item.layer]}: ${item.label}`,
            before,
            ...(value !== undefined ? { after: formatValue(value, item.value.unit) } : {}),
            ...(input.reason ? { reason: input.reason } : {}),
          });
        }
      });
    },

    complete(user: ValidationUser, id: string, layer: ReviewLayer): void {
      requireValidator(user);
      withStore((store) => {
        const area = findArea(store, id);
        requireOpenForMe(area, user);
        requireLease(area, layer, user);
        const open = itemsWithResolutions(area).filter(
          (i) => i.layer === layer && needsDecision(i) && !i.resolution,
        ).length;
        if (open > 0) {
          throw conflict(
            `${open} flagged item${open === 1 ? '' : 's'} still need${open === 1 ? 's' : ''} a decision: accept, correct or reject ${open === 1 ? 'it' : 'each one'}.`,
          );
        }
        (area.progress[user.id] ??= {})[layer] = 'reviewed';
        area.leases[layer] = undefined;
        audit(area, store, {
          actor: user.name,
          action: `Marked ${LAYER_LABELS[layer]} reviewed`,
          entity: 'Area',
        });
      });
    },

    review(user: ValidationUser, id: string, input: ReviewSubmit): ReviewOutcome {
      requireValidator(user);
      return withStore((store) => {
        const area = findArea(store, id);
        const role = requireOpenForMe(area, user);
        if (input.outcome === 'flagged' && !input.notes?.trim()) {
          throw new ApiError(
            problem('VALIDATION_FAILED', 'Say what the problem is so the area can be fixed.'),
            422,
          );
        }
        if (input.outcome === 'approved' && role === 'first_review') {
          const mine = area.progress[user.id] ?? {};
          const missing = LAYERS.filter((l) => mine[l] !== 'reviewed');
          if (missing.length) {
            throw conflict(
              `Mark every layer reviewed before approving the area. Still to do: ${missing.map((l) => LAYER_LABELS[l]).join(', ')}.`,
            );
          }
        }
        let review = area.reviews.find((r) => r.reviewer.id === user.id);
        if (!review) {
          review = {
            reviewer: { id: user.id, name: user.name },
            ordinal: area.reviews.length + 1,
            outcome: null,
            started_at: iso(),
            completed_at: null,
          };
          area.reviews.push(review);
        }
        review.outcome = input.outcome;
        review.completed_at = iso();
        if (input.notes) review.notes = input.notes;
        for (const layer of LAYERS) {
          if (area.leases[layer]?.holder.id === user.id) area.leases[layer] = undefined;
        }

        if (input.outcome === 'flagged') {
          const outcome: AreaReview = structuredClone(review);
          audit(area, store, {
            actor: user.name,
            action: 'Flagged a problem; the area returned to review',
            entity: 'Area',
            reason: input.notes ?? '',
          });
          // A new review round: earlier reviews stay in the history, decisions on items are kept.
          area.number += 1;
          area.status = 'returned';
          area.reviews = [];
          area.progress = {};
          area.leases = {};
          return {
            review: outcome,
            status: area.status,
            merged: false,
            message: 'Flagged. The area went back to review, and designers using it will be told.',
          };
        }

        audit(area, store, {
          actor: user.name,
          action:
            role === 'first_review' ? 'Approved the area (first review)' : 'Confirmed the area',
          entity: 'Area',
          ...(input.notes ? { reason: input.notes } : {}),
        });
        const merged = maybeMerge(area, store);
        if (!merged) area.status = 'awaiting_reviews';
        const done = approvals(area);
        return {
          review: structuredClone(review),
          status: area.status,
          merged,
          message: merged
            ? 'Verified. The area is now part of the main library.'
            : `Approved. It now needs a review by a different validator (${done} of ${store.settings.required_reviews} reviews).`,
        };
      });
    },

    history(user: ValidationUser, id: string): AuditEntry[] {
      requireValidator(user);
      return withStore((store) => structuredClone(findArea(store, id).history));
    },

    settings(user: ValidationUser): DataSettings {
      if (!user.capabilities.includes('data_admin')) throw hidden();
      return withStore((store) => ({ ...store.settings }));
    },

    updateSettings(user: ValidationUser, patch: Partial<DataSettings>): DataSettings {
      if (!user.capabilities.includes('data_admin')) throw hidden();
      return withStore((store) => {
        const required = patch.required_reviews;
        if (required !== undefined) {
          if (!Number.isInteger(required) || required < 2 || required > 5) {
            throw new ApiError(
              problem('VALIDATION_FAILED', 'Required reviews must be a whole number from 2 to 5.'),
              422,
            );
          }
          if (required !== store.settings.required_reviews) {
            const before = store.settings.required_reviews;
            store.settings.required_reviews = required;
            for (const area of store.areas.filter((a) => a.status !== 'merged')) {
              audit(area, store, {
                actor: user.name,
                action: 'Changed the required reviews',
                entity: 'Settings',
                before: String(before),
                after: String(required),
              });
              maybeMerge(area, store);
            }
          }
        }
        if (patch.context_band_m !== undefined)
          store.settings.context_band_m = patch.context_band_m;
        return { ...store.settings };
      });
    },

    /** Designer-facing status of an area (for the mock data-status route). */
    designerStatus(areaId: string): {
      status: 'provisional' | 'verified' | 'returned_to_review';
      corrections: { label: string; before: string; after: string }[];
    } {
      const store = load();
      const area = store.areas.find((a) => a.area_id === areaId);
      if (!area) return { status: 'provisional', corrections: [] };
      const items = baseItems(area);
      const corrections = Object.entries(area.resolutions)
        .filter(([, r]) => r.action === 'correct' && r.value !== undefined)
        .map(([itemId, r]) => {
          const item = items.find((i) => i.id === itemId);
          return {
            label: item ? `${item.value.label} of ${item.label}` : itemId,
            before: item ? formatValue(item.value.value, item.value.unit) : '',
            after: formatValue(r.value, item?.value.unit ?? null),
          };
        });
      const status =
        area.status === 'merged'
          ? 'verified'
          : area.status === 'returned'
            ? 'returned_to_review'
            : 'provisional';
      return { status, corrections };
    },

    /** Test helper: forget all state. */
    reset(): void {
      save(seed(now()));
    },
  };
}

function validateCorrection(item: ReviewItem, raw: unknown): number | string {
  if (item.value.options) {
    if (typeof raw !== 'string' || !item.value.options.includes(raw)) {
      throw new ApiError(
        problem('VALIDATION_FAILED', `Choose one of: ${item.value.options.join(', ')}.`),
        422,
      );
    }
    return raw;
  }
  const n = typeof raw === 'number' ? raw : Number(raw);
  const [min, max, label] =
    item.value.unit === 'floors' ? [1, 150, 'Floors'] : [1, 120, 'Width in metres'];
  if (
    !Number.isFinite(n) ||
    n < min ||
    n > max ||
    (item.value.unit === 'floors' && !Number.isInteger(n))
  ) {
    throw new ApiError(
      problem(
        'VALIDATION_FAILED',
        `${label} must be ${item.value.unit === 'floors' ? 'a whole number' : 'a number'} from ${min} to ${max}.`,
      ),
      422,
    );
  }
  return n;
}

function safeSessionStorage(): Pick<Storage, 'getItem' | 'setItem'> | null {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
}
