import { createStore, useStore } from 'zustand';
import { api, mock, type DesignVariant, type ProjectState } from '@/api';
import {
  initialContext,
  initialState,
  transition,
  type JourneyEvent,
  type JourneyState,
  type Step,
} from './machine';
import { hasProgress, stateFromServer } from './resume';

interface JourneyStore {
  /** A cache of each project's journey; the server holds the progress (T043). */
  journeys: Record<string, JourneyState>;
  send: (projectId: string, event: JourneyEvent) => JourneyState;
  /** Put a journey loaded from the server in place, unless one is already there. */
  hydrate: (projectId: string, state: JourneyState) => JourneyState;
}

export function seededState(projectId: string, requested: Step): JourneyState {
  if (!mock || requested === 'describe') return initialState();
  const seed = mock.seedJourney(projectId, {
    confirmed: requested !== 'review',
    withVariant: requested === 'refine' || requested === 'export',
  });
  const context = {
    ...initialContext(),
    briefText: seed.briefText,
    briefId: seed.briefId,
    site: seed.site,
    intent: seed.intent,
    variant: seed.variant,
    readingFallback: seed.readingFallback ?? null,
  };
  if (seed.variant) context.generation = { status: 'done', stage: 8, error: null };
  return { step: requested, context };
}

/** Where the demo projects on the home screen are in their journeys. */
const MOCK_PROJECT_STEPS: Record<string, Step> = { demo: 'refine', sabarmati: 'review' };

export const journeyStore = createStore<JourneyStore>()((set, get) => ({
  journeys: {},
  send: (projectId, event) => {
    const current = get().journeys[projectId] ?? initialState();
    const next = transition(current, event);
    if (next !== current) set({ journeys: { ...get().journeys, [projectId]: next } });
    return next;
  },
  hydrate: (projectId, state) => {
    const existing = get().journeys[projectId];
    if (existing) return existing;
    set({ journeys: { ...get().journeys, [projectId]: state } });
    return state;
  },
}));

export const useJourney = (projectId: string) =>
  useStore(journeyStore, (s) => s.journeys[projectId]);

export const sendJourney = (projectId: string, event: JourneyEvent) =>
  journeyStore.getState().send(projectId, event);

export const getJourney = (projectId: string) => journeyStore.getState().journeys[projectId];

export const mockProjectStep = (projectId: string): Step | undefined =>
  MOCK_PROJECT_STEPS[projectId];

// ---------------------------------------------------------------------------------------------
// Resume from the server (T043)

/** What the server records about where the designer is. */
const positionOf = (state: JourneyState) => ({
  step: state.step,
  intent_id: state.context.intent?.id ?? null,
  variant_id: state.context.variant?.id ?? null,
});

const recorded = new Map<string, string>();
const writes = new Map<string, Promise<void>>();

/** Tell the server where the designer is, once per change, in order. */
function recordPosition(projectId: string, state: JourneyState): void {
  // Nothing to reopen before the brief is read; never overwrite the server with an empty journey.
  if (!state.context.intent) return;
  const position = positionOf(state);
  const key = JSON.stringify(position);
  if (recorded.get(projectId) === key) return;
  recorded.set(projectId, key);
  const previous = writes.get(projectId) ?? Promise.resolve();
  const write = previous
    .then(() => api.saveProjectState(projectId, position))
    .catch(() => {
      // Viewers can't record, and a failed write is retried with the next change.
      if (recorded.get(projectId) === key) recorded.delete(projectId);
    });
  writes.set(projectId, write);
}

journeyStore.subscribe((next, prev) => {
  for (const [projectId, state] of Object.entries(next.journeys)) {
    if (prev.journeys[projectId] !== state) recordPosition(projectId, state);
  }
});

const loading = new Map<string, Promise<JourneyState>>();

/**
 * Open a project's journey: from the cache when it is there, else rebuilt from the server's
 * records. `requested` is the step in the URL (null: the furthest step the records allow). In
 * mock mode a deep link to a project with no records seeds fixture state up to that step, so every
 * surface stays addressable (and testable).
 */
export function loadJourney(projectId: string, requested: Step | null): Promise<JourneyState> {
  const cached = getJourney(projectId);
  if (cached) return Promise.resolve(cached);
  const inFlight = loading.get(projectId);
  if (inFlight) return inFlight;

  const load = (async () => {
    let remote: ProjectState | null = null;
    try {
      remote = await api.getProjectState(projectId);
    } catch {
      remote = null; // unknown project or server unreachable: start from the brief
    }
    let variant: DesignVariant | null = null;
    if (remote?.current_variant_id && remote.intent) {
      try {
        variant = await api.getVariant(remote.current_variant_id);
      } catch {
        variant = null; // the design is gone: reopen at the furthest step without it
      }
    }
    const fromServer = remote ? stateFromServer(remote, variant, requested) : null;
    // Mock mode keeps every step addressable: a deep link the records can't reach is seeded.
    const unreachable = !!mock && !!requested && fromServer?.step !== requested;
    if (fromServer && hasProgress(fromServer.context) && !unreachable) {
      recorded.set(projectId, JSON.stringify(positionOf(fromServer)));
      return journeyStore.getState().hydrate(projectId, fromServer);
    }
    return journeyStore
      .getState()
      .hydrate(projectId, seededState(projectId, requested ?? 'describe'));
  })().finally(() => loading.delete(projectId));
  loading.set(projectId, load);
  return load;
}
