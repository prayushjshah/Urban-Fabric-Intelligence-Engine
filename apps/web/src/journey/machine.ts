import type { DesignIntent, DesignVariant, SiteContext } from '@pingala/schema';
import type { ReadingFallback } from '@/api/types';

/**
 * Journey state machine (T038): Describe → Review → Generate → Refine → Export.
 * Pure and framework-free. The app mounts only the surface for `state.step`.
 */

export const STEPS = ['describe', 'review', 'generate', 'refine', 'export'] as const;
export type Step = (typeof STEPS)[number];

export const STEP_LABELS: Record<Step, string> = {
  describe: 'Describe',
  review: 'Review',
  generate: 'Generate',
  refine: 'Refine',
  export: 'Export',
};

export const isStep = (value: unknown): value is Step =>
  typeof value === 'string' && (STEPS as readonly string[]).includes(value);

export type GenerationStatus = 'idle' | 'running' | 'failed' | 'done';

export interface Snapshot {
  intent: DesignIntent;
  variant: DesignVariant;
}

export interface JourneyContext {
  briefText: string;
  briefId: string | null;
  site: SiteContext | null;
  intent: DesignIntent | null;
  variant: DesignVariant | null;
  generation: {
    status: GenerationStatus;
    stage: number;
    error: string | null;
    /**
     * One plain sentence while the work is still going but something got in the way (the server
     * restarted and we are carrying on). Not an error; cleared when the design arrives.
     */
    note?: string | null;
  };
  /** Previous designs for Undo (most recent last). */
  history: Snapshot[];
  /** Building ids the designer locked. */
  locked: string[];
  /** Why the brief was read without the language model (Review says so quietly); null = it was. */
  readingFallback?: ReadingFallback | null;
}

export interface JourneyState {
  step: Step;
  context: JourneyContext;
}

export type JourneyEvent =
  | { type: 'BRIEF_CHANGED'; text: string }
  | { type: 'SITE_SET'; site: SiteContext }
  | { type: 'SITE_CLEARED' }
  | {
      type: 'INTENT_READY';
      intent: DesignIntent;
      briefId: string;
      readingFallback?: ReadingFallback | null;
    }
  /** "Read again" on Review: a fresh reading of the same brief replaces the intent. */
  | { type: 'INTENT_REREAD'; intent: DesignIntent; readingFallback: ReadingFallback | null }
  | { type: 'INTENT_UPDATED'; intent: DesignIntent }
  | { type: 'CONFIRM'; intent: DesignIntent }
  | { type: 'GENERATION_STARTED' }
  | { type: 'GENERATION_PROGRESS'; stage: number }
  | { type: 'GENERATION_NOTE'; note: string | null }
  | { type: 'GENERATION_DONE'; variant: DesignVariant }
  | { type: 'GENERATION_FAILED'; message: string }
  | { type: 'GENERATION_CANCELLED' }
  | { type: 'GENERATION_RETRY' }
  | { type: 'DESIGN_UPDATED'; intent: DesignIntent; variant: DesignVariant }
  | { type: 'UNDO' }
  | { type: 'TOGGLE_LOCK'; elementId: string }
  | { type: 'EXPORT' }
  | { type: 'GO_TO'; step: Step };

export const initialContext = (): JourneyContext => ({
  briefText: '',
  briefId: null,
  site: null,
  intent: null,
  variant: null,
  generation: { status: 'idle', stage: 0, error: null, note: null },
  history: [],
  locked: [],
  readingFallback: null,
});

export const initialState = (): JourneyState => ({ step: 'describe', context: initialContext() });

/** Whether the brief and site are both present (enables "Read my brief"). */
export const canReadBrief = (ctx: JourneyContext) =>
  ctx.briefText.trim().length > 0 && ctx.site !== null;

/** Guards: may the journey show this step given what exists? */
export function canEnter(step: Step, ctx: JourneyContext): boolean {
  switch (step) {
    case 'describe':
      return true;
    case 'review':
      return ctx.intent !== null && ctx.site !== null;
    case 'generate':
      return ctx.intent?.status === 'confirmed' && ctx.generation.status !== 'done';
    case 'refine':
    case 'export':
      return ctx.variant !== null;
  }
}

/** The furthest step the context allows, used when a requested step is not reachable. */
export function furthestStep(ctx: JourneyContext): Step {
  for (let i = STEPS.length - 1; i >= 0; i--) {
    const step = STEPS[i] as Step;
    // Export is only entered deliberately; land on Refine instead.
    if (step === 'export') continue;
    if (canEnter(step, ctx)) return step;
  }
  return 'describe';
}

/** Resolve a requested step (e.g. from the URL) to one the journey may show. */
export function resolveStep(requested: Step, ctx: JourneyContext): Step {
  return canEnter(requested, ctx) ? requested : furthestStep(ctx);
}

export function transition(state: JourneyState, event: JourneyEvent): JourneyState {
  const { step, context: ctx } = state;
  const next = (patch: Partial<JourneyContext>, nextStep: Step = step): JourneyState => ({
    step: nextStep,
    context: { ...ctx, ...patch },
  });

  switch (event.type) {
    case 'BRIEF_CHANGED':
      return next({ briefText: event.text });

    case 'SITE_SET':
      return next({ site: event.site });

    case 'SITE_CLEARED':
      return next({ site: null });

    case 'INTENT_READY':
      if (step !== 'describe' || !canReadBrief(ctx)) return state;
      return next(
        {
          intent: event.intent,
          briefId: event.briefId,
          variant: null,
          history: [],
          generation: initialContext().generation,
          readingFallback: event.readingFallback ?? null,
        },
        'review',
      );

    case 'INTENT_REREAD':
      if (step !== 'review') return state;
      return next({ intent: event.intent, readingFallback: event.readingFallback });

    case 'INTENT_UPDATED':
      if (step !== 'review') return state;
      return next({ intent: event.intent });

    case 'CONFIRM':
      if (step !== 'review' || event.intent.status !== 'confirmed') return state;
      return next(
        {
          intent: event.intent,
          variant: null,
          history: [],
          locked: [],
          generation: { status: 'idle', stage: 0, error: null, note: null },
        },
        'generate',
      );

    case 'GENERATION_STARTED':
      if (step !== 'generate' || ctx.generation.status !== 'idle') return state;
      return next({ generation: { status: 'running', stage: 0, error: null, note: null } });

    case 'GENERATION_PROGRESS':
      if (ctx.generation.status !== 'running') return state;
      return next({
        generation: { ...ctx.generation, stage: Math.max(ctx.generation.stage, event.stage) },
      });

    case 'GENERATION_NOTE':
      if (ctx.generation.status !== 'running') return state;
      return next({ generation: { ...ctx.generation, note: event.note } });

    case 'GENERATION_DONE':
      if (ctx.generation.status !== 'running') return state;
      // Auto-advance to Refine when the first design is ready.
      return next(
        {
          variant: event.variant,
          generation: { ...ctx.generation, status: 'done', stage: 8, error: null, note: null },
        },
        step === 'generate' ? 'refine' : step,
      );

    case 'GENERATION_FAILED':
      if (ctx.generation.status !== 'running') return state;
      return next({ generation: { ...ctx.generation, status: 'failed', error: event.message } });

    case 'GENERATION_RETRY':
      if (ctx.generation.status !== 'failed') return state;
      return next({ generation: initialContext().generation });

    case 'GENERATION_CANCELLED':
      if (step !== 'generate') return state;
      return next(
        {
          generation: initialContext().generation,
          intent: ctx.intent && { ...ctx.intent, status: 'awaiting_review' },
        },
        'review',
      );

    case 'DESIGN_UPDATED':
      if (step !== 'refine' || !ctx.intent || !ctx.variant) return state;
      return next({
        history: [...ctx.history, { intent: ctx.intent, variant: ctx.variant }],
        intent: event.intent,
        variant: event.variant,
      });

    case 'UNDO': {
      if (step !== 'refine') return state;
      const previous = ctx.history.at(-1);
      if (!previous) return state;
      return next({
        history: ctx.history.slice(0, -1),
        intent: previous.intent,
        variant: previous.variant,
      });
    }

    case 'TOGGLE_LOCK': {
      if (step !== 'refine') return state;
      const locked = ctx.locked.includes(event.elementId)
        ? ctx.locked.filter((id) => id !== event.elementId)
        : [...ctx.locked, event.elementId];
      return next({ locked });
    }

    case 'EXPORT':
      if (step !== 'refine' || !ctx.variant) return state;
      return next({}, 'export');

    case 'GO_TO':
      if (event.step === step || !canEnter(event.step, ctx)) return state;
      return next({}, event.step);
  }
}
