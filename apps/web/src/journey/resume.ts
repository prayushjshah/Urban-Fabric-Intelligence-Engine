import type { DesignVariant, ProjectState } from '@/api/types';
import {
  furthestStep,
  initialContext,
  resolveStep,
  type JourneyContext,
  type JourneyState,
  type Step,
} from './machine';

/**
 * Resume (T043): the server is the source of truth for a project's progress. The journey is
 * rebuilt from `GET /projects/{id}/state`; the in-memory journey is only a cache of it.
 */

/** The journey context the server's records describe. */
export function contextFromState(
  state: ProjectState,
  variant: DesignVariant | null,
): JourneyContext {
  const context = initialContext();
  context.briefText = state.brief?.text ?? '';
  context.briefId = state.brief?.id ?? null;
  context.site = state.site;
  context.intent = state.intent;
  if (variant && state.intent) {
    context.variant = variant;
    context.generation = { status: 'done', stage: 8, error: null };
  }
  return context;
}

/** Whether the server holds any progress for the project. */
export const hasProgress = (context: JourneyContext) =>
  context.briefId !== null || context.site !== null || context.intent !== null;

/**
 * The step to open: the one asked for when the records allow it, else the furthest one they
 * allow (a project opened from the projects home lands on Refine with its design).
 */
export function resumeStep(context: JourneyContext, requested: Step | null): Step {
  return requested ? resolveStep(requested, context) : furthestStep(context);
}

export function stateFromServer(
  state: ProjectState,
  variant: DesignVariant | null,
  requested: Step | null,
): JourneyState {
  const context = contextFromState(state, variant);
  return { step: resumeStep(context, requested), context };
}
