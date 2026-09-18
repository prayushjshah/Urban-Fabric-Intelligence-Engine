import { createStore, useStore } from 'zustand';
import { mock } from '@/api';
import {
  initialContext,
  initialState,
  transition,
  type JourneyEvent,
  type JourneyState,
  type Step,
} from './machine';

interface JourneyStore {
  journeys: Record<string, JourneyState>;
  send: (projectId: string, event: JourneyEvent) => JourneyState;
  /**
   * Make sure a journey exists for the project. In mock mode, opening a step route directly seeds
   * schema-valid fixture state up to that step so every surface is addressable (and testable).
   */
  ensure: (projectId: string, requested: Step) => JourneyState;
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
  ensure: (projectId, requested) => {
    const existing = get().journeys[projectId];
    if (existing) return existing;
    const state = seededState(projectId, requested);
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
